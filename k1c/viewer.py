"""Orthographic preview with per-pixel depth and directional lighting."""
from array import array
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from math import ceil, cos, hypot, sin
from threading import Event
import tkinter as tk


def render(mesh, bounds, bed, yaw, pitch, zoom, pan, width, height, stopped):
    """Render a PPM image. Camera-space depth increases towards the observer."""
    low, high = bounds
    cx, cy, cz = ((a + b) / 2 for a, b in zip(low, high))
    ca, sa = cos(yaw), sin(yaw)
    cp, sp = cos(pitch), sin(pitch)

    def camera(x, y, z):
        x, y, z = x-cx, y-cy, z-cz
        rotated_y = sa*x + ca*y
        return ca*x - sa*y, sp*rotated_y - cp*z, cp*rotated_y + sp*z

    corners = [camera(*p) for p in product(*zip(low, high))]
    dx, dy = (max(axis)-min(axis) for axis in list(zip(*corners))[:2])
    scale = .82 * zoom * min(width/max(dx, 1e-8), height/max(dy, 1e-8))
    ox, oy = width/2 + pan[0], height/2 + pan[1]

    def project(p):
        x, y, z = camera(*p)
        return ox+x*scale, oy+y*scale, z*scale

    colors = bytearray(width*height)
    depths = array("f", [float("-inf")]) * len(colors)

    def triangle(p, q, r, bed_face=False):
        ux, uy, uz = (b-a for a, b in zip(p, q))
        vx, vy, vz = (b-a for a, b in zip(p, r))
        nx, ny, nz = uy*vz-uz*vy, uz*vx-ux*vz, ux*vy-uy*vx
        if abs(nz) < 1e-10:
            return
        gradient_x, gradient_y = -nx/nz, -ny/nz
        length = hypot(nx, ny, nz)
        diffuse = (-.43*nx - .62*ny + .65*nz) / length
        light = max(0, diffuse if nz > 0 else -diffuse)
        shade = 1 if bed_face else 2 + round(250*light)
        top, middle, bottom = sorted((p, q, r), key=lambda point: point[1])
        # Fill horizontal spans at pixel centres. Interpolate depth on the face plane.
        for start, end in ((top, middle), (middle, bottom)):
            first = max(0, ceil(start[1]-.5))
            last = min(height, ceil(end[1]-.5))
            if first >= last:
                continue
            short = (end[0]-start[0])/(end[1]-start[1])
            long = (bottom[0]-top[0])/(bottom[1]-top[1])
            for row in range(first, last):
                y = row + .5
                a = start[0]+(y-start[1])*short
                b = top[0]+(y-top[1])*long
                x0 = max(0, ceil(min(a, b)-.5))
                x1 = min(width, ceil(max(a, b)-.5))
                if x0 >= x1:
                    continue
                offset = row*width
                if bed_face:
                    colors[offset+x0:offset+x1] = bytes([shade])*(x1-x0)
                    continue
                z = p[2]+(x0+.5-p[0])*gradient_x+(y-p[1])*gradient_y
                for index in range(offset+x0, offset+x1):
                    if z > depths[index]:
                        depths[index] = z
                        colors[index] = shade
                    z += gradient_x

    if bed:
        bx, by = (value/2 for value in bed)
        a, b, c, d = [project((cx+x, cy+y, low[2])) for x, y in
                      ((-bx, -by), (bx, -by), (bx, by), (-bx, by))]
        triangle(a, b, c, True)
        triangle(a, c, d, True)
    points = []
    for i, vertex in enumerate(mesh.vertices):
        if i % 2048 == 0 and stopped.is_set():
            return None
        points.append(project(vertex))
    for i, (a, b, c) in enumerate(mesh.faces):
        if i % 512 == 0 and stopped.is_set():
            return None
        triangle(points[a], points[b], points[c])
    palette = [(23, 35, 47), (37, 55, 68)]
    for i in range(254):
        t = i/253
        palette.append((int(50+126*t), int(104+120*t), int(108+111*t)))
    rgb = bytearray(len(colors)*3)
    for i, channel in enumerate(zip(*palette)):
        rgb[i::3] = colors.translate(bytes(channel))
    return f"P6\n{width} {height}\n255\n".encode() + rgb


class Viewer(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg="#17232f", highlightthickness=0)
        self.mesh = self.bed = self.future = self.photo = None
        self.yaw, self.pitch, self.zoom = .55, .65, 1
        self.pan = (0, 0)
        self.pending = False
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.stopped = Event()
        self.bind("<Destroy>", self.close)
        self.bind("<Configure>", self.schedule)
        for button in (1, 3):
            self.bind(f"<ButtonPress-{button}>", self.start_drag)
            self.bind(f"<B{button}-Motion>", lambda event, b=button: self.drag(event, b))
        self.bind("<MouseWheel>", lambda event: self.wheel(1 if event.delta > 0 else -1))
        self.bind("<Button-4>", lambda event: self.wheel(1))
        self.bind("<Button-5>", lambda event: self.wheel(-1))

    def close(self, event):
        self.stopped.set()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def show(self, mesh):
        self.stopped.set()
        self.stopped = Event()
        self.mesh = mesh
        self.bounds = mesh.bounds()
        self.yaw, self.pitch, self.zoom, self.pan = .55, .65, 1, (0, 0)
        self.delete("all")
        self.create_text(16, 16, anchor="nw", text="Dibujando pieza…", fill="#c6d6e5")
        self.schedule()

    def schedule(self, event=None):
        if not self.pending:
            self.pending = True
            if self.future is None:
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
        width, height = self.winfo_width(), self.winfo_height()
        if self.mesh is None:
            self.delete("all")
            self.create_text(width/2, height/2, text="Importa un STL o 3MF", fill="#c6d6e5")
            return
        factor = max(1, ceil((width*height/1_600_000)**.5))
        mesh = self.mesh
        self.future = self.pool.submit(render, mesh, self.bounds, self.bed, self.yaw,
                                       self.pitch, self.zoom, tuple(v/factor for v in self.pan),
                                       ceil(width/factor), ceil(height/factor), self.stopped)

        def finish():
            if not self.future.done():
                self.after(20, finish)
                return
            future, self.future = self.future, None
            try:
                ppm = future.result()
                if ppm and self.mesh is mesh:
                    photo = tk.PhotoImage(master=self, data=ppm, format="PPM")
                    self.photo = photo.zoom(factor) if factor > 1 else photo
                    self.delete("all")
                    self.create_image(0, 0, image=self.photo, anchor="nw")
                    self.create_text(12, height-14, anchor="w", fill="#c6d6e5",
                                     text="Izquierdo · girar    Derecho · mover    Rueda · zoom")
            finally:
                if self.pending:
                    self.after_idle(self.draw)
        self.after(20, finish)
