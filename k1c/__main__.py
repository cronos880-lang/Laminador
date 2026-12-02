"""Desktop application entry point."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from math import isfinite
import os
import re
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .automatic import (COMPARE_MODES, MODES, PATTERNS, USER_MARK, Catalog, first, material_summary,
                        pattern_label, stand_up, template_profile)
from .mesh import load_mesh, place_flat
from .project import (CrealityAdapter, import_profiles, installations, open_in_creality,
                      output_file, rectangle, user_preset_dirs)
from .viewer import Viewer

STATE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state") / "K1CPrintOptimizer"
FIELDS = 4  # layer, infill, hole compensation, infill pattern


class App:
    def __init__(self, root):
        self.root = root
        root.title("K1C Print Optimizer")
        root.minsize(1060, 620)
        if root.tk.call("tk", "windowingsystem") == "win32":
            root.state("zoomed")
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.adapter = CrealityAdapter()
        self.mesh = self.base_mesh = self.source = self.template = self.template_base = None
        self.standing = False
        self.profile = self.exported = self.executable = self.catalog = None
        self.installation = None
        self.labels = {}
        self.nozzle, self.printer, self.material = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.mode = tk.StringVar(value="Estándar")
        self.active_mode = "Estándar"
        self.mode_edits = {}
        self.orientation = ""
        self.preferences = STATE / "seleccion.json"
        self.status = tk.StringVar(value="Listo")
        self.engine = tk.StringVar(value="Buscando Creality Print…")
        self.profile_label = tk.StringVar(value="Elige la boquilla y el material que tienes montados.")
        self.analysis = tk.StringVar(value="Importa una pieza para calcular sus dimensiones.")
        self.notes = tk.StringVar()
        self.layer, self.infill, self.holes, self.pattern = (tk.StringVar() for _ in range(FIELDS))
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root, padding=16)
        left.grid(row=0, column=0, sticky="ns")
        ttk.Button(left, text="Importar STL o 3MF", command=self.import_mesh).pack(fill="x", pady=4)
        self.boxes = {}
        for key, label, variable, action in (
            ("nozzle", "Boquilla montada (mm)", self.nozzle, self.select_nozzle),
            ("printer", "Perfil de impresora", self.printer, self.select_printer),
            ("material", "Material (★ = perfil tuyo)", self.material, self.select_material),
            ("mode", "Tipo de pieza", self.mode, self.select_mode),
        ):
            ttk.Label(left, text=label).pack(anchor="w", pady=(8, 2))
            box = ttk.Combobox(left, textvariable=variable, state="readonly", width=30)
            box.pack(fill="x")
            box.bind("<<ComboboxSelected>>", action)
            self.boxes[key] = box
        self.boxes["mode"].configure(values=MODES)
        ttk.Label(left, textvariable=self.profile_label, wraplength=250,
                  justify="left").pack(fill="x", pady=12)
        self.print_fields = []
        for label, variable in (("Altura de capa (mm)", self.layer), ("Relleno (%)", self.infill)):
            ttk.Label(left, text=label).pack(anchor="w", pady=(6, 2))
            entry = ttk.Entry(left, textvariable=variable, state="disabled")
            entry.pack(fill="x")
            self.print_fields.append(entry)
        ttk.Label(left, text="Patrón de relleno").pack(anchor="w", pady=(6, 2))
        pattern = ttk.Combobox(left, textvariable=self.pattern, values=list(PATTERNS),
                               state="disabled")
        pattern.pack(fill="x")
        self.print_fields.append(pattern)

        menu = tk.Menu(root)
        project = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label="Proyecto", menu=project)
        project.add_command(label="Guardar proyecto", command=self.save)
        project.add_command(label="Abrir proyecto", command=self.restore)
        project.add_separator()
        project.add_command(label="Importar perfiles de Creality (.json o .zip)…",
                            command=self.import_presets)
        project.add_command(label="Recargar perfiles de Creality Print", command=self.reload)
        project.add_command(label="Usar plantilla personal (proyecto 3MF)…", command=self.import_profile)
        project.add_command(label="Localizar Creality Print…", command=self.locate)
        project.add_command(label="Compensación de agujeros…", command=self.edit_settings)
        validation = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label="Validación", menu=validation)
        validation.add_command(label="Comparar los 4 tipos de pieza en una cama…", command=self.compare)
        root.config(menu=menu)
        for variable in (self.layer, self.infill, self.holes, self.pattern):
            variable.trace_add("write", self.mark_edited)

        self.viewer = Viewer(root)
        self.viewer.grid(row=0, column=1, sticky="nsew")
        right = ttk.Frame(root, padding=16)
        right.grid(row=0, column=2, sticky="ns")
        ttk.Label(right, text="Análisis de la pieza", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(right, textvariable=self.analysis, wraplength=240, justify="left").pack(fill="x", pady=8)
        ttk.Label(right, text="Qué se ajusta", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(8, 0))
        ttk.Label(right, textvariable=self.notes, wraplength=240, justify="left").pack(fill="x", pady=8)
        ttk.Label(right, textvariable=self.engine, wraplength=240, justify="left").pack(fill="x", pady=8)

        footer = ttk.Frame(root, padding=12)
        footer.grid(row=1, column=0, columnspan=3, sticky="ew")
        ttk.Button(footer, text="Guardar 3MF preparado", command=self.export).pack(side="left", padx=4)
        ttk.Button(footer, text="Abrir en Creality Print", command=self.open_result).pack(side="left", padx=4)
        ttk.Button(footer, text="Salir", command=root.destroy).pack(side="right", padx=4)
        ttk.Label(root, textvariable=self.status, padding=(16, 5)).grid(
            row=2, column=0, columnspan=3, sticky="ew")
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        self.background("Buscando la instalación…", installations, self.set_installation)

    # Background work ---------------------------------------------------------------

    def mark_edited(self, *_):
        self.exported = None

    def background(self, label, job, done):
        if self.busy:
            return
        self.busy = True
        for box in self.boxes.values():
            box.configure(state="disabled")
        for entry in self.print_fields:
            entry.configure(state="disabled")
        self.status.set(label)
        future = self.pool.submit(job)

        def poll():
            if not future.done():
                self.root.after(70, poll)
                return
            self.busy = False
            for box in self.boxes.values():
                box.configure(state="readonly")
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
        ready = self.profile is not None and not self.busy
        for entry in self.print_fields:
            entry.configure(state=("readonly" if isinstance(entry, ttk.Combobox) else "normal")
                            if ready else "disabled")
        if self.profile is None:
            for variable in (self.layer, self.infill, self.pattern):
                variable.set("")

    def fail(self, error):
        logging.exception("Operación fallida")
        self.status.set("Operación fallida")
        messagebox.showerror("K1C Print Optimizer", f"{error}\n\nConsulta el registro si el error se repite.")

    # Creality installation and presets --------------------------------------------

    def locate(self):
        if self.busy:
            return
        name = filedialog.askopenfilename(title="Localiza CrealityPrint.exe",
                                          filetypes=[("Creality Print", "CrealityPrint.exe")])
        if name:
            path = Path(name)
            self.set_installation([(path, path.parent.name)])

    def reload(self):
        if self.installation and not self.busy:
            self.set_installation([self.installation])
            self.status.set("Perfiles recargados")

    def import_presets(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(
            title="Perfiles exportados desde Creality Print",
            filetypes=[("Perfiles de Creality", ("*.json", "*.zip"))])
        if path:
            def done(saved):
                self.reload()
                names = "\n".join(f"• {name}" for _, name in saved)
                messagebox.showinfo("Perfiles importados", f"Perfiles añadidos:\n{names}")
            self.background("Importando perfiles…", lambda: import_profiles(path), done)

    def set_installation(self, found):
        for exe, version in found:
            match = re.search(r"(?<![0-9])7\.[23](?:\.\d+)*(?![0-9])", version)
            directory = exe.parent / "resources" / "profiles"
            if not match or not (directory / "Creality.json").is_file():
                continue
            catalog = Catalog(directory, match.group(), user_preset_dirs(match.group()))
            if not catalog.nozzles:
                continue
            self.executable, self.catalog, self.installation = exe, catalog, (exe, version)
            self.boxes["nozzle"].configure(values=sorted(catalog.nozzles))
            saved = self.saved_selection()
            nozzle = saved.get("nozzle", "0.4")
            if nozzle not in catalog.nozzles:
                nozzle = "0.4" if "0.4" in catalog.nozzles else sorted(catalog.nozzles)[0]
            self.nozzle.set(nozzle)
            self.printer.set(saved.get("printer", ""))
            self.material.set(saved.get("material", ""))
            self.select_nozzle(keep=True)
            return
        self.engine.set("Faltan los perfiles instalados de Creality Print 7.2/7.3. Usa Proyecto → "
                        "Localizar Creality Print o carga una plantilla personal.")

    def saved_selection(self):
        try:
            saved = json.loads(self.preferences.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def remember_selection(self):
        try:
            self.preferences.parent.mkdir(parents=True, exist_ok=True)
            self.preferences.write_text(json.dumps({
                "nozzle": self.nozzle.get(), "printer": self.printer.get(),
                "material": self.material.get(), "mode": self.mode.get()}), encoding="utf-8")
        except OSError:
            logging.exception("No se pudo recordar la selección")

    def printer_labels(self):
        names = self.catalog.printers(self.nozzle.get())
        self.labels["printer"] = {(USER_MARK + n if i else n): n for i, n in enumerate(names)}
        return list(self.labels["printer"])

    def select_nozzle(self, event=None, keep=False):
        if not self.catalog or not self.nozzle.get():
            return
        self.mode_edits.clear()
        printers = self.printer_labels()
        self.boxes["printer"].configure(values=printers)
        if self.printer.get() not in printers:
            # Prefer the user's own printer profile when there is one.
            self.printer.set(printers[-1])
        self.select_printer(keep=keep)

    def select_printer(self, event=None, keep=False):
        if not self.catalog:
            return
        self.labels["material"] = self.catalog.materials(self.nozzle.get())
        materials = list(self.labels["material"])
        mine = sum(label.startswith(USER_MARK) for label in materials)
        hidden = self.catalog.hidden(self.nozzle.get())
        report = [f"Creality Print · {self.installation[1]}",
                  f"{mine} materiales tuyos disponibles con la boquilla {self.nozzle.get()} mm."]
        if hidden:
            report.append("No disponibles: " + "; ".join(f"{n} ({why})" for n, why in hidden.items()))
            logging.info("Materiales ocultos: %s", hidden)
        if not self.catalog.user["filament"]:
            report.append("No se encontraron perfiles tuyos. Usa Proyecto → Importar perfiles de Creality.")
        self.engine.set("\n".join(report))
        self.boxes["material"].configure(values=materials)
        if self.material.get() not in materials:
            self.material.set("")
        self.template = self.template_base = None
        if not keep:
            self.mode_edits.clear()
        if self.material.get():
            self.select_material()
        else:
            self.profile = self.exported = self.viewer.bed = None
            self.viewer.schedule()
            self.refresh_fields()
            self.profile_label.set("Elige el material de la bobina. Los marcados con ★ son tus "
                                   "perfiles de Creality Print, con tus temperaturas y flujo.")

    def select_material(self, event=None):
        self.mode_edits.clear()
        self.profile = self.exported = self.template = self.template_base = None
        self.remember_selection()
        self.prepare()

    def select_mode(self, event=None):
        if self.profile:
            self.remember_fields()
        self.active_mode = self.mode.get()
        self.exported = None
        self.remember_selection()
        self.prepare()

    # Profile preparation ----------------------------------------------------------

    def job(self, mode, mesh):
        """Return a callable producing (profile, notes) for the current selection."""
        if self.template_base:
            base = self.template_base
            return lambda: template_profile(base, mode, mesh)
        if not self.catalog or not self.material.get():
            return None
        catalog, nozzle = self.catalog, self.nozzle.get()
        material = self.labels.get("material", {}).get(self.material.get(), self.material.get())
        printer = self.labels.get("printer", {}).get(self.printer.get())
        return lambda: catalog.recommend(mesh, nozzle, material, mode, printer)

    def prepare(self):
        if self.busy:
            return
        self.orient()
        job = self.job(self.mode.get(), self.mesh)
        if job is None:
            return
        self.profile = None

        def apply(result):
            profile, notes = result
            self.set_profile(profile)
            self.restore_fields()
            self.analyze()
            self.notes.set("\n\n".join("• " + n for n in notes))
        self.background("Preparando los ajustes de la pieza…", job, apply)

    def set_profile(self, profile):
        _, config = profile
        xs, ys, _ = rectangle(config)
        self.profile = profile
        self.viewer.bed = xs[1]-xs[0], ys[1]-ys[0]
        self.viewer.schedule()
        for variable, value in zip((self.layer, self.infill, self.holes, self.pattern),
                                   self.suggested(config)):
            variable.set(value)
        source = (f"Plantilla {self.template.name}" if self.template else
                  f"{self.printer.get()} · {self.material.get()}")
        self.profile_label.set(
            f"{source}\n{first(config['filament_type'])} · boquilla {first(config['nozzle_diameter'])} mm\n"
            f"{material_summary(config)}\n"
            f"{config.get('wall_loops', '—')} paredes · soportes "
            f"{'activados' if str(config.get('enable_support')) == '1' else 'desactivados'}")

    @staticmethod
    def suggested(config):
        return [str(config.get("layer_height", "")), str(config.get("sparse_infill_density", "")).rstrip("%"),
                "", pattern_label(config.get("sparse_infill_pattern"))]

    def field_values(self):
        return [self.layer.get(), self.infill.get(), self.holes.get(), self.pattern.get()]

    def remember_fields(self):
        self.mode_edits[self.active_mode] = [
            value if value != initial else None
            for value, initial in zip(self.field_values(), self.suggested(self.profile[1]))]

    def restore_fields(self):
        for variable, value in zip((self.layer, self.infill, self.holes, self.pattern),
                                   self.mode_edits.get(self.mode.get(), [])):
            if value is not None:
                variable.set(value)

    @staticmethod
    def parse_fields(config, fields):
        layer_text, infill_text, holes, pattern = (list(fields) + [""] * FIELDS)[:FIELDS]
        try:
            layer = float(layer_text.replace(",", "."))
            infill = float(infill_text.replace(",", "."))
        except ValueError:
            raise ValueError("Introduce un número en la altura de capa y en el relleno.") from None
        nozzle = float(first(config["nozzle_diameter"]))
        if not 0 < layer <= nozzle * .8:
            raise ValueError(f"La altura de capa debe estar entre 0 y {nozzle*.8:g} mm (80 % de la boquilla).")
        if not 0 <= infill <= 100:
            raise ValueError("El relleno debe estar entre 0 y 100 %.")
        changes = {"layer_height": f"{layer:g}", "sparse_infill_density": f"{infill:g}%"}
        if pattern:
            changes["sparse_infill_pattern"] = PATTERNS.get(pattern, pattern)
        if holes and holes.strip():
            try:
                compensation = float(holes.replace(",", "."))
            except ValueError:
                raise ValueError("La compensación de agujeros debe ser un número.") from None
            if not isfinite(compensation):
                raise ValueError("La compensación de agujeros debe ser un número finito.")
            changes["xy_hole_compensation"] = f"{compensation:g}"
        return changes

    def changes(self):
        return self.parse_fields(self.profile[1], self.field_values())

    def edit_settings(self):
        if self.busy or self.profile is None:
            return
        box = tk.Toplevel(self.root)
        box.title("Compensación de agujeros")
        ttk.Label(box, text="Compensación de agujeros (mm), p. ej. 0.1 si salen estrechos",
                  wraplength=260).pack(anchor="w", padx=12, pady=(12, 0))
        ttk.Entry(box, textvariable=self.holes).pack(padx=12, pady=4)
        ttk.Button(box, text="Cerrar", command=box.destroy).pack(pady=8)
        box.grab_set()

    # Geometry ---------------------------------------------------------------------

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
                if self.profile:
                    self.remember_fields()
                self.set_mesh(path, mesh)
            self.background("Validando geometría…", read, apply)

    def set_mesh(self, path, mesh, prepare=True):
        self.source, self.base_mesh, self.mesh, self.exported = Path(path), mesh, mesh, None
        self.standing = False
        self.viewer.show(mesh)
        self.analyze()
        if prepare:
            self.prepare()

    def orient(self):
        """A lithophane stands on its long edge; every other part type keeps the loaded pose."""
        if self.base_mesh is None:
            return
        mesh, standing = ((stand_up(self.base_mesh)[0], True) if self.mode.get() == "Litofanía"
                          else (self.base_mesh, False))
        if mesh is not self.mesh:
            self.mesh, self.standing, self.exported = mesh, standing, None
            self.viewer.show(mesh)

    def import_profile(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(title="Proyecto guardado en Creality Print",
                                          filetypes=[("Proyecto 3MF", "*.3mf")])
        if path:
            def done(base):
                self.mode_edits.clear()
                self.template, self.template_base = Path(path), base
                self.prepare()
            self.background("Leyendo perfiles…", lambda: self.adapter.read_profile(path), done)

    def analyze(self):
        if self.mesh is None:
            return
        lo, hi = self.viewer.bounds
        size = " × ".join(f"{b-a:.2f}" for a, b in zip(lo, hi))
        self.analysis.set(f"{self.source.name}\n\nDimensiones XYZ\n{size} mm\n\n"
                          f"{len(self.mesh.faces):,} triángulos\n\n"
                          + ("Placa puesta de pie sobre su lado largo para la litofanía."
                             if self.standing else
                             self.orientation or "Se conserva la orientación original."))

    # Output -----------------------------------------------------------------------

    def compare(self):
        """Validation aid: the four part types side by side on one plate."""
        if self.busy:
            return
        if not self.mesh or not self.profile:
            messagebox.showinfo("Comparativa", "Importa la pieza y selecciona la boquilla y el material.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".3mf",
                                           initialfile=self.source.stem + "-cuatro-tipos.3mf",
                                           filetypes=[("Comparativa 3MF", "*.3mf")])
        if not path:
            return
        edits = {**self.mode_edits, self.mode.get(): [
            v if v != s else None for v, s in zip(self.field_values(), self.suggested(self.profile[1]))]}
        jobs = {mode: self.job(mode, self.base_mesh) for mode in COMPARE_MODES}
        mesh, name = self.base_mesh, self.source.stem

        def generate():
            configs = {}
            for mode in COMPARE_MODES:
                (application, config), _ = jobs[mode]()
                if mode in edits:
                    fields = [v if v is not None else s
                              for v, s in zip(edits[mode], self.suggested(config))]
                    config.update(self.parse_fields(config, fields))
                configs[mode] = config
            self.adapter.export(path, mesh, name, (application, configs["Estándar"]), {},
                                comparison=configs)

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
            messagebox.showinfo("Generar 3MF", "Carga la pieza y elige tu boquilla y material.")
            return
        try:
            changes = self.changes()
        except ValueError as error:
            messagebox.showerror("Ajustes de impresión", str(error))
            return
        path = filedialog.asksaveasfilename(defaultextension=".3mf",
                                           initialfile=f"{self.source.stem}-{self.mode.get().lower()}.3mf",
                                           filetypes=[("Proyecto 3MF", "*.3mf")])
        if path:
            if Path(path).exists():
                Path(path).unlink()  # The save dialog already asked to overwrite.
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

    # Saved projects ---------------------------------------------------------------

    def save(self):
        if self.busy or self.source is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".k1c.json",
                                           filetypes=[("Proyecto K1C", "*.k1c.json")])
        if not path:
            return
        edits = dict(self.mode_edits)
        if self.profile:
            edits[self.mode.get()] = [v if v != s else None for v, s in
                                      zip(self.field_values(), self.suggested(self.profile[1]))]
        data = {"schema": 2, "mode": self.mode.get(), "flat": bool(self.orientation),
                "mode_edits": edits, "source": str(self.source),
                "nozzle": self.nozzle.get(), "printer": self.printer.get(),
                "material": self.material.get(),
                "template": str(self.template) if self.template else None}
        try:
            if Path(path).exists():
                Path(path).unlink()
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
            if data.get("schema") not in (1, 2) or not isinstance(data.get("source"), str):
                raise ValueError("Formato de proyecto incompatible.")
            mode = data.get("mode", "Estándar")
            edits = data.get("mode_edits", {})
            if (mode not in MODES or not isinstance(edits, dict)
                    or any(k not in MODES or not isinstance(v, list) or not 3 <= len(v) <= FIELDS
                           or not all(s is None or isinstance(s, str) for s in v) for k, v in edits.items())):
                raise ValueError("Ajustes de modo inválidos.")
            if data.get("schema") == 1:
                # Version 1 stored the current fields outside mode_edits.
                edits[mode] = [data.get(k) for k in ("layer", "infill", "holes")]
            data["mode_edits"] = {k: (v + [None] * FIELDS)[:FIELDS] for k, v in edits.items()}
            mesh = load_mesh(data["source"])
            mesh, orientation = place_flat(mesh) if data.get("flat") else (mesh, "")
            base = self.adapter.read_profile(data["template"]) if data.get("template") else None
            return data, mesh, base, orientation

        def apply(result):
            data, mesh, base, self.orientation = result
            self.active_mode = data["mode"]
            self.mode.set(self.active_mode)
            if base:
                self.template, self.template_base = Path(data["template"]), base
            else:
                self.template = self.template_base = None
                if self.catalog and data.get("nozzle") in self.catalog.nozzles:
                    self.nozzle.set(data["nozzle"])
                    self.boxes["printer"].configure(values=self.printer_labels())
                    self.printer.set(data.get("printer") or self.catalog.nozzles[data["nozzle"]])
                    self.labels["material"] = self.catalog.materials(data["nozzle"])
                    self.boxes["material"].configure(values=list(self.labels["material"]))
                    self.material.set(data.get("material", ""))
                elif data.get("material"):
                    raise ValueError("Localiza Creality Print para recuperar los perfiles de este proyecto.")
            self.mode_edits = data["mode_edits"]
            self.set_mesh(data["source"], mesh)

        self.background("Abriendo proyecto…", read, apply)


def main():
    from logging.handlers import RotatingFileHandler

    STATE.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(STATE / "diagnostico.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    root = tk.Tk()
    app = App(root)
    if "--comprobar" in sys.argv:
        # Build check: start the whole interface, then close after a moment.
        root.after(3000, root.destroy)
    try:
        root.mainloop()
    finally:
        app.pool.shutdown(cancel_futures=True)


if __name__ == "__main__":
    main()
