# Licencias

**Gestor de biblioteca musical.** Copyright (C) 2026, los autores de Gestor de biblioteca musical.

Es software libre: puedes redistribuirlo y modificarlo según la Licencia Pública General Affero de GNU (AGPL), publicada por la Free Software Foundation, en su versión 3 o cualquier versión posterior. Se distribuye con la esperanza de que sea útil, pero **sin ninguna garantía**, ni siquiera la de comercialización o idoneidad para un fin concreto. El texto completo está en `LICENSE`.

Identificador: `AGPL-3.0-or-later`.

## Programas de otros

La imagen los incluye sin modificar. Cada uno conserva su licencia.

| Programa | Licencia | Cómo se usa |
|---|---|---|
| mutagen, Unidecode | GPL-2.0-or-later | Biblioteca |
| ffmpeg y sus bibliotecas (paquete de Ubuntu) | GPL-2.0-or-later | Programa aparte |
| aiohttp | Apache-2.0 y MIT | Biblioteca |
| requests, aiosignal, frozenlist, multidict, propcache, yarl | Apache-2.0 | Biblioteca |
| packaging | Apache-2.0 o BSD-2-Clause | Biblioteca |
| beets, mediafile, attrs, charset-normalizer, confuse, filetype, jellyfish, platformdirs, pyrate-limiter, PyYAML, requests-ratelimiter, urllib3 | MIT | Biblioteca |
| idna, lap | BSD-3-Clause y BSD-2-Clause | Biblioteca |
| numpy | BSD-3-Clause, 0BSD, MIT, Zlib y CC0-1.0 | Biblioteca |
| certifi | MPL-2.0 | Biblioteca |
| aiohappyeyeballs, typing_extensions, Python | PSF-2.0 | Biblioteca |
| Resto del sistema Ubuntu | Varias. Ver `/usr/share/doc/*/copyright` dentro de la imagen | Sistema base |

## Compatibilidad

No hay conflictos:

- **GPL-2.0-or-later:** permite aplicar la versión 3, y el artículo 13 de la GPL 3 permite combinarla con la AGPL 3. Con «solo GPL 2» no sería posible.
- **Apache-2.0:** compatible con la versión 3 de la GPL y la AGPL, no con la 2.
- **MPL-2.0:** permite combinarse con la AGPL, salvo que un archivo lo excluya. certifi no lo hace.
- **MIT, BSD, PSF, Zlib y CC0:** permisivas y compatibles. Exigen conservar sus avisos, que siguen dentro de cada paquete instalado.

Quien distribuya la imagen ya construida tiene que ofrecer también el código de los programas con licencia GPL. Al instalar desde esta carpeta, es cada Home Assistant quien los descarga de Ubuntu y PyPI.

## Datos, carátulas y letras de otros servicios

La aplicación no incluye ninguno: los pide cada instalación cuando hacen falta. Revisado el 1-1-2027; lo que vale es el texto de cada servicio.

| Servicio | Condiciones |
|---|---|
| [MusicBrainz](https://musicbrainz.org/doc/About/Data_License) | Los datos principales, que son los que se usan, tienen licencia CC0. Las etiquetas, géneros y valoraciones tienen otra (CC BY-NC-SA 3.0) y no se usan. El servicio es gratuito para uso no comercial, con una petición por segundo y la aplicación identificada |
| [Cover Art Archive](https://musicbrainz.org/doc/Cover_Art_Archive) | Las carátulas son de sus dueños. Se usan bajo la responsabilidad de cada persona |
| [LRCLIB](https://lrclib.net/docs) | Pide identificar la aplicación y respetar los tiempos de espera. No indica ninguna licencia para las letras, que son de sus autores |
| [fanart.tv](https://fanart.tv/terms-and-conditions/) | Opcional, con la clave y las condiciones que acepta cada persona. Las imágenes son de sus dueños |

Las pruebas incluyen respuestas grabadas de MusicBrainz, solo con datos CC0. Las capturas y los archivos de prueba usan música, carátulas y textos inventados.

## Marcas

Home Assistant, Music Assistant, MusicBrainz, LRCLIB, fanart.tv y los demás nombres son de sus dueños. Se mencionan solo para decir con qué funciona la aplicación. Es un proyecto independiente, sin relación con ellos ni respaldo suyo, y no usa sus logotipos.

## Letra de la interfaz

IBM Plex Sans, Copyright (C) 2019 IBM Corp., con la SIL Open Font License 1.1. Son los archivos que publica Fontsource (`@fontsource-variable/ibm-plex-sans` 5.3.1), sin cambiarlos: el alfabeto latino y su ampliación. Van dentro de la aplicación y no se piden a Internet. Su licencia está en `mlm/static/fonts/OFL.txt`. Permite distribuirla con programas de cualquier licencia.

## Icono y logotipo

Hechos para esta aplicación, con su misma licencia. El texto del logotipo se dibujó con la fuente Inter (SIL Open Font License 1.1) y está convertido a trazados.
