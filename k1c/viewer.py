"""Orthographic mesh preview drawn with Tk."""
from math import cos, sin
import tkinter as tk


class Viewer(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg="#17232f", highlightthickness=0)
        self.mesh = None
        self.center = (0, 0, 0)
        self.scale = 1
        self.yaw, self.pitch, self.zoom = .55, .65, 1
        self.pan = (0, 0)
        self.bed = None
        self.pending = False
        self.bind("<Configure>", self.schedule)
        for button in (1, 3):
            self.bind(f"<ButtonPress-{button}>", self.start_drag)
            self.bind(f"<B{button}-Motion>", lambda event, b=button: self.drag(event, b))
        self.bind("<MouseWheel>", lambda event: self.wheel(1 if event.delta > 0 else -1))
        self.bind("<Button-4>", lambda event: self.wheel(1))
        self.bind("<Button-5>", lambda event: self.wheel(-1))

    def show(self, mesh):
        self.mesh = mesh
        lo, hi = mesh.bounds()
        self.bounds = lo, hi
        self.center = tuple((a+b)/2 for a, b in zip(lo, hi))
        self.scale = max(max(b-a for a, b in zip(lo, hi)), 1e-6)
        self.zoom, self.pan = 1, (0, 0)
        length = len(mesh.faces)
        self.faces = mesh.faces[::max(1, (length+4999)//5000)]
        self.schedule()

    def schedule(self, event=None):
        if not self.pending:
            self.pending = True
            self.after_idle(self.draw)

    def start_drag(self, event):
        self.last = event.x, event.y

    def drag(self, event, button):
        dx, dy = event.x-self.last[0], event.y-self.last[1]
        self.last = event.x, event.y
        if button == 1:
            self.yaw += dx*.012
            self.pitch = min(1.55, max(-1.55, self.pitch + dy*.012))
        else:
            self.pan = self.pan[0]+dx, self.pan[1]+dy
        self.schedule()

    def wheel(self, direction):
        self.zoom = min(12, max(.15, self.zoom * (1.12 ** direction)))
        self.schedule()

    def draw(self):
        self.pending = False
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if self.mesh is None:
            self.create_text(width/2, height/2, text="Importa un STL o 3MF", fill="#c6d6e5")
            return
        cy, sy = cos(self.yaw), sin(self.yaw)
        cp, sp = cos(self.pitch), sin(self.pitch)
        cx, cy0, cz = self.center
        bed_extent = max(self.bed or (0, 0))
        scale = .68 * min(width, height) * self.zoom / max(self.scale, bed_extent)
        ox, oy = width/2+self.pan[0], height/2+self.pan[1]

        def project(p):
            x, y, z = p[0]-cx, p[1]-cy0, p[2]-cz
            xa, ya = cy*x-sy*y, sy*x+cy*y
            return ox+scale*xa, oy-scale*(cp*z-sp*ya), cp*ya+sp*z

        if self.bed:
            bx, by = (axis/2 for axis in self.bed)
            z = self.bounds[0][2]
            points = [project((cx+x, cy0+y, z))[:2]
                      for x, y in ((-bx, -by), (bx, -by), (bx, by), (-bx, by))]
            self.create_polygon(points, fill="#223442", outline="#6c8a9b")
        projected = {i: project(self.mesh.vertices[i]) for i in {i for face in self.faces for i in face}}
        order = sorted(self.faces, key=lambda face: -sum(projected[i][2] for i in face))
        for a, b, c in order:
            p, q, r = projected[a], projected[b], projected[c]
            area = (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
            self.create_polygon(p[:2], q[:2], r[:2], fill="#6dbba8" if area > 0 else "#3d857e",
                                outline="#254f55")
        self.create_text(12, height-14, anchor="w", fill="#c6d6e5",
                         text="Izquierdo · girar    Derecho · mover    Rueda · zoom")
        if len(self.faces) < len(self.mesh.faces):
            self.create_text(12, 14, anchor="w", fill="#c6d6e5",
                             text="Vista parcial de la malla")
