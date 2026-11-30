from threading import Event
import unittest

from k1c.mesh import Mesh
from k1c.viewer import render


class Preview(unittest.TestCase):
    def test_dense_surface_has_no_missing_faces_and_fits_small_part(self):
        # A square tiled by 7,200 triangles, on a much larger printer bed.
        n = 60
        vertices = [(x/n, y/n, 0) for y in range(n+1) for x in range(n+1)]
        faces = []
        for y in range(n):
            for x in range(n):
                a = y*(n+1)+x
                faces.extend(((a, a+1, a+n+2), (a, a+n+2, a+n+1)))
        mesh = Mesh(vertices, faces)
        data = render(mesh, mesh.bounds(), (220, 220), 0, 1.55, 1, (0, 0), 100, 100, Event())
        pixels = data.split(b"\n", 3)[3]
        for y in range(12, 88):
            for x in range(12, 88):
                self.assertGreater(pixels[3*(100*y+x)+1], 100)
