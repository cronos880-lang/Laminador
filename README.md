# K1C Print Optimizer

Candidata V0.1 para preparar piezas de la Creality K1C en Windows. Importa geometría STL o 3MF, muestra una vista interactiva y genera un proyecto 3MF con los perfiles de una plantilla local de Creality Print. La apertura y edición del resultado en Creality Print 7.2 y 7.3 sigue pendiente de validación en Windows.

## Primera prueba en Windows

1. Extrae el código en una carpeta nueva. Necesitas Python 3.12 para Windows con Tcl/Tk y el lanzador `py`, además de tu instalación de Creality Print. La aplicación usa la biblioteca estándar y no necesita paquetes de pip.
2. En Creality Print, elige **Creality K1C**, la boquilla real y el perfil de un solo filamento. Importa un cubo pequeño y guarda el proyecto como 3MF. Guarda una plantilla por combinación de máquina, boquilla, filamento y proceso que quieras reutilizar.
3. Ejecuta `iniciar.cmd`. Importa una pieza con **Importar STL o 3MF** y selecciona el proyecto anterior con **Elegir perfil desde 3MF**.
4. Ajusta la altura de capa y el relleno, si procede. La compensación XY de agujeros es opcional, en milímetros. Déjala vacía para conservar el valor de la plantilla.
5. Pulsa **Generar 3MF** y elige un nombre nuevo. Pulsa **Abrir en Creality Print**. Si la detección no encuentra la aplicación, elige su `CrealityPrint.exe`.
6. En Creality Print, comprueba la geometría, posición, boquilla, material, altura de capa, relleno y, si lo editaste, el valor de compensación. Guarda una copia desde Creality Print, vuelve a abrirla y lamina en local para completar la comprobación.

**Guardar proyecto** crea un archivo `.k1c.json` con las rutas del modelo y de la plantilla y los valores del formulario. Conserva los archivos referenciados en sus rutas para reabrir el proyecto. Los 3MF de salida son archivos independientes. Para volver a un ajuste anterior, abre su proyecto guardado o vuelve a seleccionar la plantilla original.

## Alcance de la candidata

- El material, la boquilla y el proceso se seleccionan mediante plantillas, a partir de tus propios perfiles. La detección de la aplicación usa el Registro de Windows y las carpetas estándar de Creality. El nombre de la carpeta es solo una pista si falta la versión del Registro.
- Al importar geometría 3MF se combinan las mallas y sus transformaciones en una pieza y una placa de salida. El color, los modificadores semánticos, los soportes pintados y la separación por placas quedan fuera de esta importación.
- El exportador centra la caja de la pieza sobre la base del perfil, baja la pieza a Z = 0 y comprueba dimensiones. Creality Print debe comprobar zonas excluidas y restricciones de laminado. El visor dibuja una muestra para mallas de más de 5.000 triángulos. La importación admite hasta 400.000 triángulos y archivos de hasta 96 MiB.
- La aplicación abre el editor local por petición del usuario. La exportación carece de G-code y de acciones de impresora.
- El registro rotativo en Windows está en `%LOCALAPPDATA%\K1CPrintOptimizer\diagnostico.log`.

## Pruebas y arquitectura

Ejecuta `py -3.12 -m unittest discover -s tests -v`. Las pruebas cubren STL ASCII/binario, límites, referencias inválidas y lectura de los ajustes y geometría en los 3MF generados. Los metadatos de entrada de las pruebas son sintéticos. Se ejercitó la interfaz con Tk sobre Linux, con diálogos de archivo simulados y operaciones reales de importación, exportación, guardado y reapertura.

`mesh.py` valida e importa geometría. `viewer.py` renderiza la vista. `project.py` contiene el adaptador Creality y la detección del ejecutable. `__main__.py` coordina la interfaz, el trabajo en segundo plano y el guardado local. El optimizador automático y la calibración corresponden a hitos posteriores.

[Investigación técnica y comprobaciones pendientes](docs/investigacion.md)
