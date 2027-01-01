# Gestor de biblioteca musical para Home Assistant

**Mantén entre varias personas la música que tienes en casa, desde el navegador y con la posibilidad de deshacer.**

[![Añadir el repositorio a mi Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fsearotor%2Fha-gestor-biblioteca-musical)

> **Versión experimental (0.1.0.dev15).** Empieza con una copia de unos pocos álbumes, no con tu biblioteca. Ten siempre otra copia de tu música, desconectada.

*A Home Assistant app to import, tag and back up a shared local music library. The interface and the documentation are in Spanish only, for now.*

![La biblioteca en un ordenador: los artistas, los álbumes y uno abierto](docs/capturas/ordenador.png)

## Por qué existe

Si usas [Music Assistant](https://www.music-assistant.io/) en Home Assistant con una biblioteca local, sabrás que los archivos hay que subirlos a mano al NAS o al disco donde guardas la música, y que las etiquetas se editan con otro programa.

Al crecer mi biblioteca, me encontré con el problema de mantener los metadatos de la discografía que he ido adquiriendo a lo largo de los años, porque Music Assistant no se encarga de eso. Esa tarea suele acabar en manos de una sola persona, con un programa en un solo ordenador y la carpeta de red expuesta a cualquier error. Un título mal puesto, una carátula que falta o un álbum duplicado se quedan así porque arreglarlo es una molestia.

Este gestor cubre esa carencia: facilita importar, etiquetar y mantener tu biblioteca local, y avisa a Music Assistant de los cambios. Puede usarlo cualquier persona de la casa con cuenta en Home Assistant, con los permisos que le dé un administrador.

En la práctica:

- **Cualquiera de la casa puede hacerlo**, desde un ordenador o un móvil, con su cuenta de Home Assistant y los permisos que le des.
- **Nadie necesita entrar en la carpeta de red.** Todo pasa por un solo sitio, que hace los cambios de uno en uno.
- **Equivocarse no sale caro.** Importar no toca lo que ya tenías y las ediciones se pueden deshacer. Lo borrado va a una papelera.
- **Tu música no sale de casa.** A Internet solo van consultas para encontrar datos, carátulas y letras.

## Qué hace

| | |
|---|---|
| **Importar** | Subes un álbum. Lo identifica en MusicBrainz y le pone carátula y letras. Si hay dudas, espera a que decidas |
| **Editar** | Títulos, artistas, año, género, carátulas y letras, de una canción o de muchas. Ves el antes y el después |
| **Ordenar** | Carpetas, géneros y una papelera de la que se puede recuperar |
| **Reparar y convertir** | Arregla archivos que no dejan cambiar sus datos y convierte WAV, Ogg, WMA y otros formatos, sin tocar el original |
| **Copias de seguridad** | De toda la música, o solo de etiquetas, carátulas y letras. Se restauran desde la propia aplicación |
| **Music Assistant** | Le avisa de los cambios, actualiza sus listas al mover carpetas y crea enlaces para compartir un álbum |

No extrae CD, no descarga música y no sustituye a un reproductor.

| Editar un álbum | En el móvil |
|---|---|
| ![Editar los datos de un álbum, con el valor anterior debajo del que cambia](docs/capturas/editar.png) | ![La lista de álbumes en un móvil](docs/capturas/movil.png) |

## Qué necesitas

- **Home Assistant OS** en un equipo x86-64 (`amd64`). En Raspberry Pi y otros ARM no funciona todavía.
- **Supervisor 2026.10.4 o posterior.** Con uno anterior nadie puede administrar la aplicación, por seguridad.
- Tu música en una **carpeta de red**, añadida a Home Assistant con uso **Multimedia**. Edita FLAC, M4A y MP3.
- Unos 2 GB libres en Home Assistant. Más, si subes álbumes grandes o vídeos.
- **Music Assistant** es opcional.

## Instalación

1. En **Configuración > Sistema > Almacenamiento**, añade la carpeta de red de tu música con uso **Multimedia**. Si se llama `musica`, quedará en `/media/musica`.
2. Pulsa el botón de arriba. O hazlo a mano: en **Configuración > Aplicaciones > Instalar aplicación**, abre el menú de los tres puntos, elige **Repositorios** y añade `https://github.com/searotor/ha-gestor-biblioteca-musical`.
3. Instala **Gestor de biblioteca musical**. Se construye en tu equipo y tarda varios minutos.
4. En la pestaña **Configuración**, escribe la carpeta, por ejemplo `/media/musica`, y guarda.
5. Inicia la aplicación y activa **Mostrar en el panel lateral**.

La primera vez lee toda la biblioteca, sin cambiar ningún archivo. La [guía de instalación y seguridad](docs/INSTALACION.md) explica cómo preparar el NAS, qué probar primero y cómo proteger tu música.

## Uso básico

**Dar permisos.** Quien entra por primera vez solo puede consultar. Un administrador de Home Assistant le sube el nivel en **Configuración > Permisos**.

**Importar un álbum.** Pulsa **Añadir** y elige los archivos, una carpeta o un ZIP. Si la coincidencia es clara, se importa solo. Si no, queda en espera y eliges tú.

**Editar.** Abre el álbum, entra en **Datos y carátula** o en **Letras**, cambia lo que quieras y pulsa **Revisar y guardar**.

**Deshacer.** En **Historial**, abre el cambio y pulsa **Deshacer este cambio**. Tienes 90 días.

**Hacer una copia.** En **Copias**. Para la completa hace falta otra carpeta de red, mejor en otro equipo.

Todo lo demás está en el **[manual de uso](app/DOCS.md)**, que también puedes leer en la pestaña **Documentación** de la aplicación.

## Seguridad y privacidad

- Solo se entra a través de Home Assistant. No abre puertos ni maneja la contraseña del NAS.
- No tiene permisos sobre Home Assistant y no sale de la carpeta de tu biblioteca.
- Lo que se sube se trata como no fiable y se analiza aislado, sin red.
- No hay telemetría. El [manual](app/DOCS.md#privacidad) dice qué se consulta en Internet y a quién.

¿Has encontrado un fallo de seguridad? Cuéntalo en privado, como explica [SECURITY.md](SECURITY.md).

## Ayuda y desarrollo

- Dudas y fallos, en [Issues](https://github.com/searotor/ha-gestor-biblioteca-musical/issues). Antes de pegar un registro, quita los nombres y las rutas que no quieras hacer públicos.
- [Registro de cambios](app/CHANGELOG.md)
- [Desarrollo](docs/DESARROLLO.md) y [especificación](docs/ESPECIFICACION.md)

El código se ha escrito con ayuda de inteligencia artificial, con pruebas automáticas y revisiones de seguridad.

## Licencia y avisos

Software libre, con licencia [AGPL 3 o posterior](LICENSE), **sin ninguna garantía**. Copyright 2026, los autores de Gestor de biblioteca musical. Las licencias de lo que utiliza están en [LICENCIAS.md](app/LICENCIAS.md).

Es un proyecto independiente. No tiene relación con Home Assistant, Music Assistant, la Open Home Foundation, MusicBrainz, Cover Art Archive, LRCLIB ni fanart.tv, ni cuenta con su respaldo. Los nombres pertenecen a sus dueños y solo se usan para decir con qué funciona.

La música, las carátulas y las letras tienen sus propios derechos. Usa la aplicación solo con música que tengas derecho a copiar. Los datos de MusicBrainz son gratuitos para uso no comercial: un negocio tiene que consultar sus condiciones.
