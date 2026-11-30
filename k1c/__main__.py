"""Desktop application entry point."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .mesh import load_mesh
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
        self.executable = None
        self.status = tk.StringVar(value="Listo")
        self.engine = tk.StringVar(value="Buscando Creality Print…")
        self.profile_label = tk.StringVar(value="Selecciona una plantilla 3MF de la K1C.")
        self.analysis = tk.StringVar(value="Importa una pieza para calcular sus dimensiones.")
        self.layer, self.infill, self.holes = (tk.StringVar() for _ in range(3))
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root, padding=16)
        left.grid(row=0, column=0, sticky="ns")
        self.button(left, "Importar STL o 3MF", self.import_mesh)
        self.button(left, "Elegir perfil desde 3MF", self.import_profile)
        ttk.Label(left, textvariable=self.profile_label, wraplength=230).pack(fill="x", pady=12)
        for label, variable in (("Altura de capa (mm)", self.layer), ("Relleno (%)", self.infill),
                                ("Compensación de agujeros (mm)", self.holes)):
            ttk.Label(left, text=label).pack(anchor="w", pady=(8, 2))
            ttk.Entry(left, textvariable=variable).pack(fill="x")
            variable.trace_add("write", self.mark_edited)
        ttk.Label(left, text="Deja la compensación vacía para conservar la de la plantilla.",
                  wraplength=230).pack(anchor="w", pady=12)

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
            ("Analizar pieza", self.analyze), ("Generar 3MF", self.export),
            ("Abrir en Creality Print", self.open_result), ("Guardar proyecto", self.save),
            ("Abrir proyecto", self.restore), ("Salir", root.destroy),
        ):
            ttk.Button(footer, text=label, command=command).pack(side="left", padx=4)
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
        self.status.set(label)
        future = self.pool.submit(job)

        def poll():
            if not future.done():
                self.root.after(70, poll)
                return
            self.busy = False
            try:
                result = future.result()
                self.status.set("Listo")
                done(result)
            except Exception as error:
                self.fail(error)
        self.root.after(70, poll)

    def fail(self, error):
        logging.exception("Operación fallida")
        self.status.set("Operación fallida")
        messagebox.showerror("K1C Print Optimizer", f"{error}\n\nConsulta el registro si el error se repite.")

    def set_installation(self, found):
        if found:
            self.executable, version = found[0]
            self.engine.set(f"Creality Print · {version}\n{self.executable}")
        else:
            self.engine.set("Creality Print no detectado. Puedes elegir su ejecutable al abrir un resultado.")

    def import_mesh(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[("Modelos STL y 3MF", ("*.stl", "*.3mf"))])
        if path:
            self.background("Validando geometría…", lambda: load_mesh(path),
                            lambda mesh: self.set_mesh(path, mesh))

    def set_mesh(self, path, mesh):
        self.source, self.mesh, self.exported = Path(path), mesh, None
        self.viewer.show(mesh)
        self.analyze()

    def import_profile(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(title="Proyecto guardado en Creality Print",
                                          filetypes=[("Proyecto 3MF", "*.3mf")])
        if path:
            self.background("Leyendo perfiles…", lambda: self.adapter.read_profile(path),
                            lambda profile: self.set_profile(path, profile))

    def set_profile(self, path, profile):
        application, config = profile
        xs, ys, _ = rectangle(config)
        self.template, self.profile = Path(path), profile
        self.viewer.bed = xs[1]-xs[0], ys[1]-ys[0]
        self.viewer.schedule()
        self.layer.set(str(config.get("layer_height", "")))
        self.infill.set(str(config.get("sparse_infill_density", "")).rstrip("%"))
        self.holes.set("")
        self.profile_label.set(
            f"Creality K1C · {config['nozzle_diameter'][0]} mm\n"
            f"{config['filament_type'][0]} · {config['filament_settings_id'][0]}\n"
            f"{config.get('print_settings_id', 'Proceso de la plantilla')}\n{application}"
        )

    def analyze(self):
        if self.mesh is None:
            return
        lo, hi = self.viewer.bounds
        size = " × ".join(f"{b-a:.2f}" for a, b in zip(lo, hi))
        self.analysis.set(f"{self.source.name}\n\nDimensiones XYZ\n{size} mm\n\n"
                          f"{len(self.mesh.faces):,} triángulos\n\n"
                          "Al exportar, la pieza se centra en la base y se conserva su orientación.")

    def changes(self):
        layer = float(self.layer.get().replace(",", "."))
        infill = float(self.infill.get().replace(",", "."))
        config = self.profile[1]
        nozzle = float(config["nozzle_diameter"][0])
        if not 0 < layer <= nozzle:
            raise ValueError(f"La altura de capa debe ser mayor que cero y como máximo {nozzle:g} mm.")
        if not 0 <= infill <= 100:
            raise ValueError("El relleno debe estar entre 0 y 100 %.")
        changes = {"layer_height": f"{layer:g}", "sparse_infill_density": f"{infill:g}%"}
        if self.holes.get().strip():
            from math import isfinite

            compensation = float(self.holes.get().replace(",", "."))
            if not isfinite(compensation):
                raise ValueError("La compensación dimensional debe ser un número finito.")
            changes["xy_hole_compensation"] = f"{compensation:g}"
        return changes

    def export(self):
        if self.busy:
            return
        if self.mesh is None or self.profile is None:
            messagebox.showinfo("Generar 3MF", "Importa una pieza y selecciona una plantilla de la K1C.")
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
                            lambda _: self.export_complete(path, changes))

    def export_complete(self, path, changes):
        try:
            current = self.changes()
        except ValueError:
            current = None
        self.exported = Path(path) if current == changes else None
        self.status.set(f"Archivo guardado en {path}")

    def open_result(self):
        if self.busy:
            return
        if self.exported is None:
            messagebox.showinfo("Abrir en Creality Print", "Genera el 3MF con los ajustes actuales.")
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
        data = {"schema": 1, "source": str(self.source),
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
            mesh = load_mesh(data["source"])
            profile = self.adapter.read_profile(data["template"]) if data["template"] else None
            return data, mesh, profile

        def apply(result):
            data, mesh, profile = result
            if profile:
                self.set_profile(data["template"], profile)
            else:
                self.profile = self.template = self.viewer.bed = None
                self.profile_label.set("Selecciona una plantilla 3MF de la K1C.")
            self.set_mesh(data["source"], mesh)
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
