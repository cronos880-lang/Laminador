# K1C Print Optimizer

Aplicación ligera para Windows que prepara piezas para la Creality K1C. Abres un STL, eliges **tu** material (con tus temperaturas y flujo calibrados en Creality Print) y el tipo de pieza. El programa ajusta el proceso de laminado y genera un 3MF listo para abrir en Creality Print.

## Instalación

**Opción fácil (recomendada):** descarga `K1C-Print-Optimizer.exe` de la sección [Releases](https://github.com/cronos880-lang/Laminador/releases) y ábrelo. No hay que instalar nada más que Creality Print 7.2 o 7.3. La primera vez Windows SmartScreen puede avisar de que es de un editor desconocido (el ejecutable no está firmado): pulsa «Más información → Ejecutar de todas formas».

**Desde el código:** con Python 3.10 o posterior para Windows (opciones por defecto de python.org), extrae el ZIP de `entregas/` y ejecuta `iniciar.cmd`.

Cada persona ve sus propios perfiles de Creality Print: el programa no lleva perfiles de nadie dentro. Está pensado solo para la Creality K1C.

## Uso

1. Abre `K1C-Print-Optimizer.exe` (o `iniciar.cmd` si usas el código).
2. Comprueba la **boquilla montada** y el **perfil de impresora**. Si tienes uno propio en Creality Print aparece marcado con ★ y se elige por defecto.
3. Elige el **material**. Tus perfiles de Creality Print salen primero, marcados con ★. Debajo del selector verás las temperaturas, el flujo y el pressure advance que se van a usar: son los de tu perfil, sin tocar.
4. Pulsa **Importar STL o 3MF**. Las piezas planas se tumban solas sobre su cara más ancha.
5. Elige el **tipo de pieza**. El panel «Qué se ajusta» explica cada cambio. Puedes corregir la altura de capa, el relleno y el patrón de relleno; tus cambios se recuerdan por tipo de pieza.
6. Pulsa **Abrir en Creality Print** (o **Guardar 3MF preparado**) y revisa el laminado antes de imprimir.

## Tipos de pieza

El material nunca cambia: temperatura, flujo, PA, ventilador y retracción vienen de tu perfil. El tipo de pieza solo modifica el proceso. Cada decisión se explica en el panel «Qué se ajusta», y las fuentes están en [docs/investigacion.md](docs/investigacion.md).

| Tipo | Qué cambia (boquilla 0,4) |
|---|---|
| **Pruebas** | Capa más gruesa disponible (0,24 mm), 2 paredes, 3 capas de techo y 2 de suelo, 10 % de relleno en rejilla. Para comprobar medidas y encajes. |
| **Estándar** | Proceso normal de 0,20 mm, 3 paredes, 20 % de relleno cúbico. |
| **Mecánica** | 0,20 mm, unos 2,4 mm de paredes (6 con boquilla 0,4), techos y suelos de 1,2 y 1,0 mm, 40 % de relleno cúbico. Orden de paredes interior/exterior/interior para que las medidas salgan exactas, salvo voladizos de más de 45°. |
| **Visual** | Capa de 0,12 mm si hay curvas o caras inclinadas (si no, la que mejor reproduce la altura). Generador de paredes clásico, o Arachne si al menos un 5 % de la superficie tiene menos de 3 anchos de línea de grosor. Orden interior/exterior/interior, o interior/exterior con pared precisa si hay voladizos de más de 45°. Pared exterior a 120 mm/s y 2000 mm/s² como máximo, costura alineada, costura en bisel solo en contornos curvos, alisado solo si hay techos planos, sin cruzar paredes, solape relleno/pared del 15 % y 15 % de relleno cúbico. |
| **Litofanía** | La placa se pone de pie sobre su lado largo. Capa de 0,12 mm, Arachne, 10 paredes y relleno al 100 %, paredes lentas (60/100 mm/s), borde de 6 mm, sin soportes ni alisado. Usa filamento blanco. |

Con boquillas de 0,6 y 0,8 las alturas y paredes se escalan con el diámetro. Salvo en Litofanía, se activan los soportes automáticos si la orientación tiene voladizos por debajo del ángulo de soporte del proceso.

## De dónde salen tus perfiles

El programa lee los perfiles de usuario de Creality Print en `%APPDATA%\Creality\Creality Print\<7.0|7.3>\user\<id>\` (carpetas `filament`, `machine` y `process`) y resuelve su herencia con los de fábrica. Solo muestra los materiales compatibles con la K1C y la boquilla elegida. El 3MF incluye el nombre de tu perfil y de su perfil base para que Creality Print lo reconozca.

- Si creas o cambias un perfil en Creality Print mientras el programa está abierto, usa **Proyecto → Recargar perfiles de Creality Print**.
- Si tus perfiles están en otro equipo o carpeta, expórtalos desde Creality Print y usa **Proyecto → Importar perfiles de Creality (.json o .zip)**. Se guardan en `%LOCALAPPDATA%\K1CPrintOptimizer\perfiles`.
- **Proyecto → Usar plantilla personal** parte de un proyecto 3MF guardado en Creality Print 7.2/7.3 con todos sus ajustes; el tipo de pieza se aplica encima.

## Otras funciones

- **Proyecto → Guardar/Abrir proyecto** guarda un `.k1c.json` con la ruta del modelo, la selección y tus cambios por tipo de pieza.
- **Proyecto → Compensación de agujeros** ajusta `xy_hole_compensation` si los agujeros salen estrechos.
- **Validación → Comparar los 4 tipos de pieza en una cama** coloca la pieza cuatro veces (Pruebas y Estándar delante, Mecánica y Visual detrás; Litofanía no entra), cada una con sus propios ajustes. Solo sirve para validar el programa y se retirará después.

## Límites

- Una pieza y un filamento por placa. Al importar un 3MF se combinan sus mallas; color, modificadores y soportes pintados no se importan.
- Hasta 400.000 triángulos y 96 MiB por archivo.
- El programa no genera G-code ni envía nada a la impresora: Creality Print lamina y revisa zonas excluidas.
- Registro de errores en `%LOCALAPPDATA%\K1CPrintOptimizer\diagnostico.log`.

## Pruebas y arquitectura

`py -3 -m unittest discover -s tests -v`

El ejecutable se compila en GitHub Actions (`.github/workflows/exe.yml`) al publicar una etiqueta `v*`: ejecuta las pruebas, genera el `.exe` con PyInstaller, comprueba que arranca y lo publica en Releases.

- `automatic.py`: catálogo de perfiles de fábrica y de usuario, herencias, y ajustes de cada tipo de pieza.
- `project.py`: lectura y escritura del 3MF de Creality, detección de la instalación y de las carpetas de perfiles.
- `mesh.py`: importación y validación de STL/3MF. `viewer.py`: vista previa. `__main__.py`: interfaz.

[Investigación técnica](docs/investigacion.md)
