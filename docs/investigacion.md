# Investigación para la V0.1

## Creality Print 7.2 y 7.3

Los tags públicos v7.2.1 y v7.3.3 contienen perfiles de la K1C para boquillas de 0,4, 0,6 y 0,8 mm. Los tres archivos consultados en cada tag describen una base de 220 × 220 mm y altura imprimible de 250 mm. Las dimensiones utilizadas por la aplicación se leen de la plantilla elegida. [Perfiles 7.2.1](https://github.com/CrealityOfficial/CrealityPrint/tree/v7.2.1/resources/profiles/Creality/machine) · [Perfiles 7.3.3](https://github.com/CrealityOfficial/CrealityPrint/tree/v7.3.3/resources/profiles/Creality/machine)

El ejecutable habitual es `C:\Program Files\Creality\Creality Print 7.x\CrealityPrint.exe`. El paquete contiene `resources/profiles` con los perfiles de sistema y el programa mantiene datos por versión bajo `%APPDATA%\Creality\Creality Print`. Los JSON de perfiles pueden usar `inherits`. Una plantilla guardada aporta los ajustes ya resueltos, incluidas las preferencias del usuario. El entorno de desarrollo es Linux. La versión exacta instalada en el Windows del usuario queda pendiente de detección. [Detección y rutas de referencia](https://github.com/sairaph/creality-slicer-mcp/blob/c06500c8126ed4ed367f090cd662dff6cbb34523/internal/slicer/detect.go)

El código de ambas versiones identifica `Metadata/project_settings.config` y `Metadata/model_settings.config`. El primero contiene los ajustes de laminado, el segundo enlaza objetos, partes y placas. La geometría está en documentos de modelo 3MF referenciados desde relaciones OPC. La V0.1 construye un paquete nuevo con esos elementos y los ajustes de la plantilla. Hay evidencia de estructura y reimportación local. La aceptación de los ajustes por el editor de Creality queda pendiente. [Importador 7.2.1](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.2.1/src/libslic3r/Format/bbs_3mf.cpp) · [Importador 7.3.3](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.3/src/libslic3r/Format/bbs_3mf.cpp) · [3MF Core](https://github.com/3MFConsortium/spec_core)

## Automatización y alternativas

Creality Slicer MCP es un servidor en Go dirigido a K2/K2 Combo. Separa detección, perfiles, documentos, renderizado y ejecución. El adaptador 7.2 usa `--slice` y puede cargar configuraciones separadas con `--load-settings` y `--load-filaments`. El 7.3 añade `--cli`, usa `--datadir` aislado y, en el flujo documentado, lamina un proyecto 3MF ya armado. Estas rutas necesitan verificarse con el ejecutable instalado antes de integrarlas. Los supuestos del MCP sobre máquinas y opciones CFS son específicos de su alcance. [Repositorio y licencia MIT](https://github.com/sairaph/creality-slicer-mcp/tree/c06500c8126ed4ed367f090cd662dff6cbb34523) · [Adaptador 7.2](https://github.com/sairaph/creality-slicer-mcp/blob/c06500c8126ed4ed367f090cd662dff6cbb34523/internal/slicer/dialect.go) · [Adaptador 7.3](https://github.com/sairaph/creality-slicer-mcp/blob/c06500c8126ed4ed367f090cd662dff6cbb34523/internal/slicer/dialect73.go)

Creality Print local es la primera opción porque usa los perfiles que se revisarán e imprimirán y permite abrir el proyecto directamente en Windows. OrcaSlicer es una alternativa de laminado sin coste de licencia de uso, con empaquetado propio y perfiles que habría que contrastar para K1C. Compartir la base de código y el contenedor 3MF deja pendientes la equivalencia de presets, la interpretación de ajustes y la comprobación de calidad con impresiones de referencia. Se pospone su integración hasta que aporte una ventaja comprobable. Ambos repositorios declaran AGPL-3.0. Esta implementación lee ajustes locales y lanza el ejecutable instalado por el usuario. El paquete del optimizador contiene código propio y carece de binarios, perfiles redistribuidos o código copiado de esos proyectos. [Creality Print](https://github.com/CrealityOfficial/CrealityPrint) · [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer)

## Tecnología y validación

Python 3.12 y Tk permitieron implementar y probar este alcance con la biblioteca estándar. Godot estaba disponible en Linux, pero añadir un motor gráfico separado complicaría la instalación inicial. Rust no estaba en el PATH de este entorno y no se necesita para el volumen de cálculo probado. ArtCraft y REA no estaban expuestos como herramientas MCP aquí. El flujo no requiere generación de recursos visuales y se comprobó directamente mediante Python, Tk y la inspección de los repositorios.

Para cerrar la V0.1, ejecutar el flujo del README con un 3MF guardado en cada línea de Creality Print que se quiera soportar. Registrar versión y compilación, equivalencia de ajustes visibles, guardado y reapertura del proyecto y resultado de laminado en local. La prueba solo necesita un modelo pequeño y no implica enviar trabajos a la K1C.


## Preparación automática desde STL

El flujo principal lee el índice local Creality.json y resuelve las herencias de máquina, proceso y filamento. El adaptador selecciona el proceso más fino cuando las caras inclinadas representan más del 1 % del área. En cuerpos predominantemente ortogonales calcula el error de redondeo de la altura total para cada altura de capa disponible, considerando la primera capa. Estas reglas priorizan el acabado y no predicen tolerancias físicas. La detección aproximada de voladizos utiliza el ángulo del proceso y la orientación de las normales. El laminador determina los soportes finales.

Los formatos escalares y vectoriales registrados en k1c/formats.json proceden de los tipos públicos de ajustes de las versiones 7.2.1 y 7.3.0. Las temperaturas, velocidades y demás valores se leen en la instalación del usuario. [Referencia de tipos](https://github.com/sairaph/creality-slicer-mcp/tree/c06500c8126ed4ed367f090cd662dff6cbb34523/internal/catalog/data)


## Perfiles de usuario y ajustes por tipo de pieza (diciembre 2026)

Comprobado en el código de la etiqueta v7.3.3 de Creality Print:

- La carpeta de datos es `%APPDATA%\Creality\Creality Print\<versión de datos>` (`SLIC3R_APP_KEY` = Creality; 7.2 usa `7.0` y 7.3 usa `7.3`). Los perfiles de usuario están en `user/<id>/{machine,filament,process}/*.json`, más una subcarpeta opcional `base` con perfiles raíz propios. Cada JSON guarda `name`, `inherits` (perfil de fábrica) y solo los valores cambiados (`PresetCollection::load_presets` en `Preset.cpp`).
- Al abrir un proyecto, `PresetBundle::load_config_file_config` usa `printer_settings_id`, `filament_settings_id`, `inherits_group` (proceso, filamentos, impresora) y `different_settings_to_system` para enlazar los ajustes con perfiles existentes. El exportador rellena los cuatro.
- Valores admitidos (`PrintConfig.cpp`): `ironing_type` = no ironing/top/topmost/solid; `sparse_infill_pattern` incluye grid, cubic, gyroid, 3dhoneycomb, honeycomb, triangles, crosshatch, zig-zag, concentric, lightning; `seam_position` = nearest/aligned/aligned_back/back/random; `wall_sequence` = inner wall/outer wall… `outer_wall_speed`, `outer_wall_acceleration` y `top_surface_speed` son listas en 7.3.
- Todas las claves que cambia un tipo de pieza pertenecen a `PrintObjectConfig` o `PrintRegionConfig`, así que la comparativa puede fijarlas por objeto.

Pendiente de comprobar en la impresora: que Creality Print muestre tu perfil ★ seleccionado al abrir el 3MF y que el laminado use alisado, velocidades y paredes de cada tipo.
