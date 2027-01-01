# Desarrollo

Para quien quiera entender, cambiar o probar el código. Los requisitos y las decisiones están en la [especificación](ESPECIFICACION.md), y las reglas que no se rompen, en [CLAUDE.md](../CLAUDE.md). La interfaz y la documentación van en español; el código, en inglés.

## Qué hace cada archivo

| Archivo de `app/mlm` | Qué hace |
|---|---|
| `web.py`, `static/` | Interfaz y API. Lee la biblioteca y deja peticiones; nunca escribe en ella |
| `worker.py` | Único proceso que escribe. Atiende la cola de una en una |
| `intake.py` | Abre y analiza lo subido en un proceso aparte, con límites |
| `identify.py` | Consulta MusicBrainz, a través de beets, y decide si hay dudas |
| `importer.py` | Publica un álbum de golpe, lo deshace y se recupera de los cortes |
| `addition.py` | Compara lo subido con un álbum que ya está, para completarlo |
| `editor.py`, `songs.py` | Cambia archivos de la biblioteca, comprobándolos antes, y deshace los cambios |
| `folders.py` | Crea, renombra, mueve y borra carpetas, y lleva la papelera |
| `copies.py` | Hace las copias ligera y completa, y prepara las descargas |
| `restore.py` | Comprueba una copia, la compara con la biblioteca y prepara la restauración |
| `jobs.py`, `web_copies.py` | Cola de copias y restauraciones, y sus peticiones web |
| `music_assistant.py` | Avisa a Music Assistant de lo que ha cambiado |
| `share.py` | Busca un álbum o una canción en Music Assistant para dar su enlace |
| `playlists.py` | Pone al día sus listas de reproducción tras mover carpetas |
| `online.py` | Busca carátulas y letras en los servicios activados |
| `services.py`, `pace.py` | Qué servicios se usan, en qué orden, con qué clave y a qué ritmo |
| `convert.py`, `web_convert.py` | Convierten música de otros formatos en archivos nuevos, y extraen el audio de los vídeos. El segundo también envía al navegador lo que se escucha o se ve |
| `videos.py` | Reconoce los vídeos y qué tipo de sonido llevan |
| `web_genres.py` | La lista de géneros, y cambiar uno en todas sus canciones |
| `images.py` | Convierte las imágenes recibidas a JPEG, sin sus metadatos |
| `tools.py`, `reader.py` | Ejecutan ffmpeg con límites, y beets sin seguir enlaces |
| `guard.py` | Comprueba el montaje y mantiene toda ruta dentro de la biblioteca |
| `index.py` | Índice de beets: lo crea sin tocar los archivos y busca en él |
| `arrived.py` | Desde cuándo está cada álbum |
| `activity.py` | Qué se está haciendo y qué no se ha podido hacer |
| `repair.py`, `problems.py`, `web_repair.py` | Encuentran archivos con problemas y preparan una copia arreglada |
| `supervisor.py` | Comprueba que el Supervisor es lo bastante reciente para creer quién administra |
| `store.py` | Cola, espera, diario de cambios e historial, en SQLite |

## Preparar el entorno

Las dependencias están en `app/requirements.txt`. La imagen instala `app/requirements.lock`, que añade el resumen de cada paquete: si cambias una versión, hay que cambiar los dos.

Hacen falta Python 3.12 o posterior y ffmpeg. Desde `app/`:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest -n 4
```

Algunas pruebas montan carpetas y necesitan root; sin él, se omiten. Las de `test_screen.py` necesitan también node y Playwright. En cada versión hay que añadir lo que cambia a `app/CHANGELOG.md`: es lo que Home Assistant enseña al actualizar. Para ver la interfaz con datos inventados, consulta `app/sim/local.py`.

Para probarla en un Home Assistant completo, consulta [Pruebas en un Home Assistant desechable](PRUEBAS_EN_HA.md).

## Publicar una versión

1. Cambia la versión en `app/config.yaml` y `app/mlm/__init__.py`.
2. Añade lo que cambia al principio de `app/CHANGELOG.md`.
3. Pasa todas las pruebas.
4. Fusiona en la rama principal. Home Assistant ofrece la actualización cuando vuelve a mirar el repositorio.

## Colaborar

Lo que se aporte se publica con la misma licencia del proyecto, AGPL 3 o posterior. En los ejemplos y las pruebas no pongas música, carátulas ni letras con derechos, ni datos personales.
