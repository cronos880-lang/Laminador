# K1C Print Optimizer

Aplicación ligera para Windows. Al cargar un STL, examina sus caras y sus dimensiones, elige un proceso de calidad entre los instalados para tu K1C y combina los perfiles de máquina, proceso y filamento en un 3MF.

## Preparar una pieza

1. Extrae el ZIP en una carpeta nueva. Ejecuta `iniciar.cmd` con Python 3.12 para Windows, Tcl/Tk, el lanzador `py` y Creality Print 7.2 o 7.3 instalados.
2. Revisa la **boquilla montada** y el **filamento de la bobina**. La primera vez elige el material de tu bobina. Se propone la boquilla de 0,4 mm si está disponible. Si cambias de boquilla y el material anterior carece de perfil compatible, elige otro de la lista. Cada modo muestra altura de capa y relleno desde el inicio. Puedes aceptar o editar ambos campos antes de cargar tu primer STL. El programa recuerda la combinación. Si cambias de bobina o boquilla, actualiza esa selección.
3. Pulsa **Importar STL o 3MF**. El programa comprueba si la pieza cabe, calcula la configuración en segundo plano y muestra el motivo de la elección. En STL con forma de placa y una cara lateral plana de apoyo amplio, la coloca sobre esa cara. El panel de análisis indica el cambio.
4. Elige **Pruebas**, **Estándar**, **Mecánica** o **Visual**. Los campos **Altura de capa (mm)** y **Relleno (%)** muestran la propuesta en la pantalla principal. Puedes escribir tus propios valores antes de exportar.
5. Pulsa **Abrir en Creality Print**, elige un nombre para el 3MF y revisa la vista previa del laminado. También puedes pulsar **Guardar 3MF preparado** para abrirlo después.

El material aporta sus temperaturas y refrigeración. La pieza determina qué proceso de capa se usa y si hay superficies descendentes que aconsejan activar los soportes del laminador. Esta estimación depende de la orientación y del sentido de las caras del STL. Si no se encuentra la instalación, usa **Proyecto → Localizar Creality Print**. Para perfiles personalizados sigue disponible **Proyecto → Usar plantilla personal**.

## Comparar en la impresora

Pulsa **Comparar 4 modos en una cama** para guardar un 3MF con cuatro objetos identificados por su nombre. La fila delantera contiene Pruebas a la izquierda y Estándar a la derecha. Detrás quedan Mecánica a la izquierda y Visual a la derecha. La aplicación comprueba el espacio de la cuadrícula antes de exportar. La placa usa el mismo filamento, boquilla y primera capa para todos. El proyecto conserva por objeto los ajustes de capas, relleno, paredes, soportes y velocidad incluidos por el exportador.

| Modo | Configuración inicial |
|---|---|
| Pruebas | Proceso con la capa más gruesa disponible, 10 % de relleno y dos capas de tapa por cara para acortar el laminado de piezas delgadas. |
| Estándar | Proceso normal de la boquilla y 35 % de relleno. |
| Mecánica | Proceso normal, al menos cuatro paredes y 45 % de relleno. La dirección del esfuerzo y la resistencia alcanzada requieren datos de uso y ensayo. |
| Visual | Selección de capa según las caras inclinadas y la altura de la pieza. Usa el relleno del proceso elegido. |

Los cambios manuales de altura, relleno y compensación se guardan por modo dentro del proyecto. Con una plantilla personal se parte de su altura de capa en todos los modos. Puedes modificarla por separado. Con los perfiles instalados el programa puede elegir entre las distintas alturas de capa disponibles para la boquilla.

**Guardar proyecto** crea un archivo `.k1c.json` con las rutas del modelo y de la plantilla y los valores del formulario. Conserva los archivos referenciados en sus rutas para reabrir el proyecto. Los 3MF de salida son archivos independientes. Para volver a un ajuste anterior, abre su proyecto guardado o vuelve a seleccionar la plantilla original.

## Alcance de la candidata

- La búsqueda automática usa los perfiles de fábrica instalados para el modelo Creality K1C y lee su cadena de herencia. La detección de la aplicación usa el Registro de Windows y las carpetas estándar de Creality. El nombre de la carpeta es solo una pista si falta la versión del Registro.
- Al importar geometría 3MF se combinan las mallas y sus transformaciones en una pieza y una placa de salida. El color, los modificadores semánticos, los soportes pintados y la separación por placas quedan fuera de esta importación.
- El exportador centra la caja de la pieza sobre la base del perfil, baja la pieza a Z = 0 y comprueba dimensiones. Creality Print debe comprobar zonas excluidas y restricciones de laminado. El visor encuadra la pieza, dibuja todas las caras con sombreado y calcula la superficie visible por píxel. La importación admite hasta 400.000 triángulos y archivos de hasta 96 MiB.
- La aplicación abre el editor local por petición del usuario. La exportación carece de G-code y de acciones de impresora.
- El registro rotativo en Windows está en `%LOCALAPPDATA%\K1CPrintOptimizer\diagnostico.log`.

## Pruebas y arquitectura

Ejecuta `py -3.12 -m unittest discover -s tests -v`. Las pruebas cubren STL ASCII/binario, límites, referencias inválidas y lectura de los ajustes y geometría en los 3MF generados. Los metadatos de entrada de las pruebas son sintéticos. Se ejercitó la interfaz con Tk sobre Linux, con diálogos de archivo simulados y operaciones reales de importación, exportación, guardado y reapertura.

`mesh.py` valida e importa geometría. `viewer.py` renderiza la vista. `project.py` contiene el adaptador Creality y la detección del ejecutable. `__main__.py` coordina la interfaz, el trabajo en segundo plano y el guardado local. El módulo automatic.py selecciona el proceso y comprueba voladizos. La calibración con mediciones corresponde a un hito posterior.

[Investigación técnica y comprobaciones pendientes](docs/investigacion.md)
