# Especificación del gestor de biblioteca musical

Datos técnicos comprobados el 28 de diciembre de 2026. Lo que está sin comprobar se indica.

## 1. Objetivo

Cuando la música está en archivos propios, suele mantenerla una sola persona con un programa en su ordenador. Se quiere que cualquiera de la casa pueda, desde cualquier equipo:

- **Importar** un álbum y que el servidor haga el resto.
- **Descargar y restaurar** copias de seguridad de la biblioteca.
- **Editar** lo que ya está en la biblioteca: datos, carátulas, fotos de artista y letras. La referencia es lo que permite la aplicación Música del Mac.

**Importar:**
1. La persona ripea un CD con fre:ac, o ya tiene los archivos.
2. Abre la aplicación en Home Assistant y sube el álbum.
3. El servidor lo identifica y propone metadatos, carátula y letras.
4. Si la coincidencia es clara, se importa solo. Si no, la persona elige o corrige.
5. El álbum aparece en Music Assistant.

**Editar:**
1. La persona busca un artista, álbum o canción.
2. Cambia los datos, la imagen o la letra, y revisa el antes y el después.
3. Guarda. El cambio se escribe en los archivos y queda en el historial, con opción de deshacer.

**Fuera de alcance:** ripear CD, descargar música, reorganizar en bloque la biblioteca existente y tener bibliotecas separadas por usuario.

## 2. Contexto

- Home Assistant OS en un equipo x86-64, con Music Assistant instalado como aplicación.
- Biblioteca en una carpeta SMB. HA entra con un usuario propio que solo tiene acceso a esa carpeta.
- Varias personas, con distintos sistemas operativos.

## 3. Requisitos

### Subida
- Desde el navegador, en ordenador y móvil: varios archivos sueltos o un ZIP.
- La vía normal es la web. La carpeta de entrada por red es opcional y viene **desactivada**. Si se activa, está separada de la biblioteca y usa otra cuenta.
- FLAC, M4A (AAC y ALAC) y MP3. Un formato no admitido se rechaza con un mensaje claro.
- Ignorar los archivos auxiliares de macOS y Windows (`__MACOSX`, `._*`, `.DS_Store`, `Thumbs.db`).
- No empezar hasta que la subida o la copia haya terminado.
- Un ZIP no puede escribir fuera de su carpeta temporal ni llenar el disco: limitar tamaño y número de archivos.

### Identificación
- Buscar en MusicBrainz. Umbral de importación automática configurable, 90 % por defecto.
- Si hay varias ediciones, mostrarlas con año, país, sello y número de pistas.
- Poder pegar un enlace o identificador de MusicBrainz.
- Poder importar con las etiquetas originales si el álbum no está en MusicBrainz.
- Poder corregir a mano artista, álbum, año, género, disco, número y título.
- Admitir recopilatorios y álbumes de varios discos.

### Carátulas
- Buscar en Cover Art Archive y en los demás servicios activados. Poder elegir otra o subir una imagen propia.
- Guardarla como `cover.jpg` en la carpeta del álbum. MA recomienda esta opción frente a incrustarla en cada pista.
- Incrustarla también, a tamaño moderado, como opción para otros reproductores.

### Letras
- Buscar en LRCLIB y en los demás servicios activados, con preferencia por las sincronizadas.
- Poder ver, corregir, pegar o borrar la letra de cada pista antes de importar.
- Guardarlas en la etiqueta del archivo. Opcionalmente, también en un `.lrc` con el mismo nombre. MA lee ambos.
- Que falte una letra no detiene la importación.

### Edición de la biblioteca existente
- Buscar y recorrer por artista, álbum y canción, incluido lo que no se importó con esta herramienta.
- Editar una canción, un álbum entero o varias canciones a la vez. En una selección múltiple, solo cambian los campos que la persona toca.
- Campos: título, artista, artista del álbum, álbum, compositor, género, año, número de pista y de disco, recopilatorio, comentarios y campos de ordenación.
- **Carátulas:** cambiar, subir, buscar o quitar. Se actualizan a la vez `cover.jpg` y la imagen incrustada, si existe, para que no se contradigan.
- **Fotos de artista:** subir, cambiar o quitar. Se guardan como `artist.jpg` en la carpeta del artista, nombre que MA reconoce.
- **Letras:** ver, buscar, pegar, corregir o quitar, normales y sincronizadas.
- Volver a identificar un álbum en MusicBrainz y elegir qué cambios se aceptan, campo por campo.
- Mostrar qué falta: álbumes sin carátula, sin año o sin letras.
- Editar no renombra ni mueve archivos. Hacerlo es una acción aparte, con vista previa y confirmación.
- Conservar las etiquetas que la aplicación no conozca.
- Partir de las etiquetas originales del archivo y cambiar solo las de los campos elegidos, con MediaFile, la biblioteca de etiquetas de beets. No usar `Item.write()`, que escribe todos los campos que conoce.
- Antes de guardar, comparar todas las etiquetas con las originales. Si se fuera a perder o alterar alguna que nadie ha tocado, no guardar y avisar de cuál es.
- Si el archivo cambió desde que se abrió para editar, avisar en vez de sobrescribir.
- Escribir primero en una copia temporal en la misma carpeta, comprobarla y reemplazar el original al final. Para deshacer, guardar completas las zonas de etiquetas del archivo original, con carátula y letra, y no solo los valores: así se recupera byte a byte.

### Carpetas
- Al importar, crear automáticamente las carpetas de artista y álbum.
- A mano: crear, renombrar y mover carpetas, y borrar las que estén vacías. Una carpeta con contenido va a la papelera, como un álbum.
- Solo dentro de la biblioteca. No es un explorador de archivos para el resto de Home Assistant.
- Mostrar antes las rutas de origen y destino, y cuántos archivos se mueven. Si el destino existe, no sobrescribir ni mezclar: avisar.
- Mover o renombrar es una sola operación: si falla a mitad, vuelve al estado anterior. Se puede deshacer y queda en el historial.
- Actualizar el índice de beets al mover, para que no pierda los álbumes.
- Rechazar nombres que den problemas en SMB, Windows o Music Assistant: caracteres no válidos, nombres reservados y guion bajo inicial.
- Renombrar una carpeta no cambia las etiquetas. Music Assistant se guía sobre todo por ellas, así que para corregir el nombre de un artista hay que editar los datos.

### Servicios de información
- Activados al instalar: MusicBrainz, Cover Art Archive y LRCLIB. Se puede añadir fanart.tv (carátulas), con una clave personal gratuita, y antes hay que aceptar sus condiciones.
- Un administrador de HA decide cuáles se usan y en qué orden. Se pasa al siguiente si uno no encuentra nada válido o no responde.
- Los datos de los discos vienen solo de MusicBrainz. Son libres y no ponen límites a guardarlos. Antes de añadir otro servicio de datos, comprobar que sus condiciones permiten guardarlos para siempre en las canciones.
- Al importar, la primera carátula válida. Al buscar a mano, las de todos, con su origen.
- Solo letras de esa grabación, comprobadas por duración.
- Respetar el ritmo de cada servicio entre todas las personas, y esperar lo que pida. Un fallo no hace perder lo ya encontrado.
- La dirección de los servicios no se puede cambiar. Las claves no se muestran ni se registran, y solo van en las copias de HA.
- No usar servicios cuyas condiciones no permitan este uso, ni extraer datos de páginas web. **Descartados:** Deezer (prohíbe guardar copias y exige aprobación), iTunes (sus carátulas son solo para promocionar su tienda) y lyrics.ovh (las saca de páginas web; retirado en la dev7).

### Escuchar y ver

- Escuchar en el navegador las canciones de la biblioteca, también quien solo consulta. El archivo se envía como está, sin convertir, y solo a través de Home Assistant.
- Al volver de un álbum, la lista de la biblioteca sigue donde se dejó.

### Vídeos

- Reconocerlos, señalarlos con un icono y mostrarlos en su álbum, aunque sea solo de vídeos. Un MP4 puede ser solo una canción: se mira su contenido.
- Verlos en el navegador, si admite el formato. La imagen no se convierte nunca.
- Editar los datos de MP4, M4V y MOV, con las mismas garantías que una canción: lo que se ve y se oye tiene que quedar idéntico. En los demás no se escribe nada.
- Importarlos solos, con las canciones de un álbum o en un ZIP. Con canciones van a su carpeta, y el álbum se identifica solo por las canciones. Si solo hay vídeos, quedan en espera hasta que una persona compruebe los datos.
- Extraer su audio en una canción nueva, solo cuando una persona lo pide. El sonido se copia sin convertir si es AAC, ALAC, MP3 o FLAC. Si no, se convierte a M4A, avisándolo antes. El vídeo no cambia, y se puede deshacer. Si tiene varias pistas de sonido no se elige una en silencio.
- Cambiar a `.mp4` la extensión de M4V y MOV, si por dentro son MP4. Se puede deshacer.
- Motivo: Music Assistant 2.11.3 añade como canciones los MP4 y MPG, y no ve los demás. Comprobado con una instalación de pruebas.

### Géneros

- Una lista con los que tienen las canciones y los que cree una persona. En los álbumes se eligen de esa lista, sin escribirlos. Se puede crear uno sin salir del álbum.
- Crear: quien puede editar. Renombrar, unir y eliminar: los administradores de la música, porque cambia muchas canciones. Se dice antes cuántas, cuenta para el freno y se deshace entero.
- Los géneros que trae un álbum al importarlo se añaden solos, para no detener la importación.

### Archivos en otros formatos
- Contar y mostrar la música que no es FLAC, M4A ni MP3, por carpetas, con formato, duración y tamaño. Poder escucharla si el navegador lo admite.
- Convertir archivos sueltos, una carpeta o todos, siempre en archivos nuevos. Propuesta: sin pérdida y DSD a FLAC, y con pérdida a M4A. Se puede cambiar.
- Conservar las etiquetas y la carátula que se puedan leer. Si no hay, sacar el título y el número del nombre.
- Guardar el nuevo solo si se lee entero y dura lo mismo. Si es sin pérdida, comprobar que el sonido es idéntico.
- Mantener el original hasta que un administrador de la música decida llevarlo a la papelera. Deshacer quita el nuevo y recupera el original.
- No sobrescribir, no empezar sin espacio y no admitir archivos con protección contra copia, vídeos ni varias pistas de audio. Si el original tiene capítulos o índice, no ofrecer quitarlo. Al importar, estos formatos se siguen rechazando.

### Protección de la biblioteca
- Conocer lo que ya existe antes de importar, incluido lo que no se añadió con esta herramienta.
- Construir ese índice sin escribir en los archivos: se prueba con la biblioteca montada en **solo lectura**.
- Detectar duplicados por identificador de MusicBrainz y, si falta, por artista y álbum normalizados.
- Ante un duplicado, comparar formato, calidad y pistas, y ofrecer: completar el que ya está, descartar el nuevo, conservar ambos o sustituir. Sustituir exige confirmación y guarda el anterior en una papelera.
- Copiar primero con un nombre temporal dentro de la biblioteca y publicar el álbum solo cuando esté completo. Si el destino existe, fallar.
- Poder deshacer una importación, borrando solo los archivos que esa importación creó.

### Completar un álbum
Un álbum se puede subir por partes. Las canciones de una subida posterior se añaden a la carpeta del álbum que ya está en la biblioteca, o al que aún está en espera.
- Lo decide siempre una persona. Nunca es automático.
- Solo se añade. Ningún archivo del álbum se cambia, se renombra ni se reemplaza.
- Las canciones nuevas toman los datos de álbum de las que ya están: título, artista, año y edición. Así Music Assistant no ve dos álbumes.
- Si una canción parece estar ya, por disco y número o por título, la subida queda en espera y se indica cuál. La persona puede añadir solo las que faltan.
- La carátula subida solo se guarda si el álbum no tiene ninguna.
- Las canciones se copian y comprueban aparte, y después entran una a una. Cada archivo aparece entero, aunque durante unos segundos el álbum puede verse a medio completar. Tras un corte, se termina de completar o queda como estaba.
- Deshacer quita solo lo que añadió esa subida.
- No se completa un álbum repartido en varias carpetas.

### Copias de seguridad

| | Copia ligera | Copia completa |
|---|---|---|
| Contiene | Etiquetas, carátulas, fotos, letras, historial y ajustes, sin permisos | Lo mismo más el audio |
| Sirve para | Recuperarse de ediciones equivocadas | Recuperar la biblioteca perdida |
| Se obtiene | Descarga en un solo archivo | Por artista o álbum desde el navegador; entera, en un destino de red configurado o en varias partes |

**Crear**
- A mano, y programada si hay un destino configurado. Indicar antes el tamaño y si hay espacio.
- Formato abierto: ZIP o carpetas normales, con un índice en JSON y la suma de comprobación de cada archivo. La música debe poder recuperarse **sin esta aplicación**.
- La copia completa repetida solo añade lo que ha cambiado, y conserva un número configurable de versiones.
- No guardar en ella contraseñas ni credenciales.
- Una descarga interrumpida se puede reanudar o repetir por partes.
- No importar ni editar mientras se fija el contenido de la copia, para que sea coherente.

**Restaurar**
- Toda la biblioteca, un artista o un álbum. En la copia ligera, también solo las carátulas o las letras.
- Comprobar primero que la copia está completa y no está dañada.
- Mostrar qué se añadirá, qué cambiará y qué quedará igual, y pedir confirmación.
- Por defecto se añade lo que falta y no se toca lo que exista con otro contenido. Reemplazarlo es una opción aparte.
- Nunca borrar lo que esté en la biblioteca y no en la copia.
- Guardar antes el estado actual de lo que se vaya a cambiar, para poder deshacer.
- La copia ligera reconoce cada canción por su audio, no solo por la ruta, para funcionar aunque se haya renombrado.
- Si se interrumpe, se puede continuar sin duplicar nada.
- Una copia subida se trata como cualquier archivo no fiable.
- Servir también para pasar la biblioteca a un NAS nuevo y vacío.

**Permisos:** crear, descargar y restaurar copias es solo para administradores de la música o de HA.

### Varias personas
- Acceso con la sesión de Home Assistant, también para usuarios no administradores.
- Todos ven la misma biblioteca, la misma cola y los mismos álbumes en espera.
- Si dos personas abren el mismo álbum, la segunda ve que está en uso.
- Mientras se guarda un álbum, nadie más puede editarlo, y se avisa en la biblioteca y en su página.
- Historial: quién importó o editó qué, cuándo y con qué resultado. Lo que está en marcha aparece al principio.

### Usuarios y permisos

La aplicación no crea usuarios ni contraseñas: identifica a cada persona por su sesión de Home Assistant. Solo guarda qué nivel tiene cada una.

| Acción | Consulta | Usuario | Administrador de la música | Administrador de HA |
|---|---|---|---|---|
| Ver y buscar | Sí | Sí | Sí | Sí |
| Copiar el enlace de un álbum o una canción | Sí | Sí | Sí | Sí |
| Importar, editar y deshacer | No | Sí | Sí | Sí |
| Convertir archivos y llevar esos originales a la papelera | No | Sí | Sí | Sí |
| Sustituir o borrar álbumes, vaciar la papelera | No | No | Sí | Sí |
| Crear, renombrar, mover y borrar carpetas a mano | No | No | Sí | Sí |
| Crear, descargar y restaurar copias | No | No | Sí | Sí |
| Cambiar los permisos de otros y los servicios de información | No | No | No | Sí |

**Permisos, en la pantalla de Configuración**
- Solo la ven y la usan los administradores de HA. Así, quien administre la música no puede ampliar sus permisos ni los de otros.
- Muestra a las personas que ya han entrado alguna vez, con su nivel. Quien entra por primera vez empieza en «Consulta», salvo que sea administrador de HA, hasta que un administrador de HA le suba el nivel. Mostrar en la pantalla quién acaba de llegar.
- El nivel de un administrador de HA no se puede rebajar aquí: se cambia en HA.
- Cada cambio queda en el historial: quién, a quién, nivel anterior y nuevo, y fecha. Ese registro no se puede borrar desde la aplicación.

**Reglas de seguridad**
- El administrador de HA se reconoce por `system-admin` en la cabecera `X-Remote-User-Groups` de cada petición. Ese dato no se guarda, para que retirarlo en HA tenga efecto.
- Retirarlo tiene efecto cuando la persona abre una sesión nueva del panel, porque el Supervisor recuerda los grupos hasta entonces. Se acepta ese retraso. La guía debe explicar que reiniciar el Supervisor lo aplica al momento.
- El nivel se asocia al identificador del usuario, no a su nombre, que puede cambiar.
- El servidor comprueba el nivel en cada petición. Ocultar un botón no es una protección.
- Si falta la cabecera de grupos o no se entiende, la persona no se trata como administradora de HA. Sin identificador de usuario, no entra.
- **Los permisos no se incluyen en las copias del gestor ni se restauran con ellas.** Si no, alguien podría darse permisos restaurando una copia modificada. Ya están en las copias de HA.
- Si la fase 0 demuestra que la cabecera de grupos no llega, la pantalla se sustituye por una lista en las opciones de la aplicación en HA, que solo cambia un administrador de HA.
- Una sesión compartida, como la de una tableta de pared, debería tener nivel «Consulta» y no ser administradora de HA.

### Configuración
- En la aplicación, solo para administradores de HA: permisos, servicios de información, y si se buscan carátulas y letras al importar.
- En las opciones de HA: ruta de la biblioteca, ruta de entrada, umbral, idioma preferido, días que se conservan los originales, y destino, frecuencia y número de copias.
- La ruta de la biblioteca se muestra en la aplicación, pero solo se cambia en HA.
- Cambiar de NAS solo exige volver a montar la carpeta con el mismo nombre o cambiar la ruta.

### Integración con Music Assistant
- Tras importar, pedir a MA que sincronice. Tras editar, pedirle que actualice los elementos cambiados.
- Si MA no responde, el cambio sigue siendo válido: MA sincroniza por su cuenta, cada 12 horas por defecto.
- Tras mover o renombrar carpetas, y al deshacerlo, poner al día las listas de reproducción propias de MA, que guardan la ruta de cada canción. Una entrada solo se quita cuando la nueva ya está. No se tocan otras listas ni otra música.
- Comprobar que MA muestra los datos nuevos. Puede tener guardada otra imagen o información de sus propias fuentes.

### Compartir

Un botón en cada álbum y en cada canción da un enlace que abre la app móvil de MA y hace sonar la música en ese teléfono. Se copia y se envía por donde se quiera. La seguridad va por delante de la comodidad.

- **El enlace no da acceso.** Solo lleva una dirección fija, `library://album/<número>` o `library://track/<número>`, y `player=local`. Nunca direcciones de la casa, claves, usuarios, rutas ni el nombre de la fuente. No se crean invitados ni códigos.
- **La aplicación no publica nada nuevo** ni recibe permisos sobre HA: no se activan `homeassistant_api`, `hassio_api` ni `auth_api`.
- **El navegador solo envía** el número del álbum o de la canción en el gestor y una marca de lo que se veía en la pantalla. La marca solo se compara: al volver a leer la biblioteca, un número puede pasar a ser de otro álbum. A MA solo se le hacen dos consultas de lectura, `music/albums/library_items` y `music/albums/album_tracks`.
- **Lo que responde MA no es de fiar.** Solo se acepta un `uri` completo de su biblioteca, con cifras.
- **Se decide por las rutas de los archivos,** no por el nombre. Ante la duda no hay enlace. Si a MA le faltan canciones del álbum, se avisa.
- **Copiar** se permite desde «Consulta».

Descartados: avisos al móvil con una automatización de HA (estuvieron en la dev9 y se quitaron: demasiado engorrosos de configurar), enlaces de invitado de MA (llevan al servidor), su complemento Share Links (su página pide la dirección del servidor), su web (enseña la pantalla para conectarse) y los `uri` de la carpeta (revelan la fuente y la ruta).

Comprobado con MA 2.11.3 y HA 2026.12.3:
- MA junta en uno los álbumes con el mismo título, artista y año, aunque tengan otro identificador de MusicBrainz u otra duración. Si cambia el año los separa, pero junta sus canciones. En esos casos no hay enlace.
- MA guarda aparte lo que va entre paréntesis en el título, y al buscar toma lo que hay antes de « - » por el artista.

## 4. ¿Aplicación de Home Assistant o plugin de Music Assistant?

**Decisión: aplicación de Home Assistant.** El plugin es técnicamente posible: MA 2.11.3 incluye un catálogo comunitario y permite que un plugin tenga su propia página.

| | Aplicación de HA | Plugin de MA |
|---|---|---|
| Instalación | Repositorio propio o carpeta local, puede ser privado | Catálogo comunitario: repositorio público y admisión. Cargar uno local está previsto solo para el modo de desarrollo |
| Fallos y carga | Proceso separado | Dentro del servidor de MA: un error puede cortar la reproducción |
| Subidas | `ingress_stream` permite enviarlas sin cargarlas enteras en memoria | Página aislada con límites propios; el servidor limita a 16 MB las peticiones que lee enteras. Subidas grandes sin comprobar |
| Usuarios | HA identifica a la persona en cada petición | MA también identifica al usuario |
| Dependencia | Sirve aunque se cambie de reproductor | Ligado a los cambios internos de MA |
| A favor | Independencia | Todo en una sola interfaz |

La biblioteca son archivos, y gestionarlos no depende del reproductor. Más adelante cabe un plugin pequeño que solo enlace con la aplicación.

### Qué hace ya Music Assistant

Según su [documentación](https://www.music-assistant.io/metadata/), MA **muestra** mucha información, pero no la guarda en los archivos:

| Función | En MA | En esta aplicación |
|---|---|---|
| Portadas y fotos de artista | Las busca y las muestra | Elegirlas y guardarlas junto a la música |
| Letras | Lee la etiqueta o el `.lrc` y, si faltan, busca en LRCLIB | Corregirlas y guardarlas en los archivos |
| Editar etiquetas | No; remite a programas como Picard o Mp3tag | Sí |
| Subir álbumes y avisar de duplicados al importar | No consta en la documentación | Sí |
| Buscar, explorar y reproducir | Sí | Solo lo necesario para encontrar qué editar |

- MA trata los archivos como de solo lectura, salvo dos opciones desactivadas por defecto que escriben ReplayGain e identificadores AcoustID y MusicBrainz. **Mantenerlas desactivadas**, para que haya un solo programa escribiendo.
- MA da prioridad a las etiquetas de los archivos sobre las fuentes en línea, así que lo guardado aquí es lo que debe mostrar tras actualizar el elemento.
- Desde la dev5 se puede escuchar cada canción y ver cada vídeo en el navegador, para comprobar qué es. No dedicar esfuerzo a listas de reproducción, altavoces, recomendaciones ni biografías: ya están en MA.

## 5. Arquitectura propuesta

```
Navegador ── HA (ingress) ── Web y API ── Cola ── Proceso único (beets) ── Biblioteca
                                 │                        │
                           Base de datos        MusicBrainz, Cover Art
                           e historial          Archive, LRCLIB…
```

- **Biblioteca:** almacenamiento de red de HA con uso «Multimedia», visible en `/media/<nombre>`.
- **Entrada y temporales:** en `/share` o `/data`, vigilando el espacio libre.
- **Base de datos:** en `/data`, nunca en SMB. Así entra en las copias de seguridad de HA; los temporales se excluyen.

### Base de la aplicación

**Recomendación: web propia que use beets como biblioteca.**

[beets-flask](https://github.com/metasauce/beets-flask) (MIT) cubre bien la importación, pero la edición es ahora la mitad del proyecto y no la ofrece: su [hoja de ruta](https://github.com/metasauce/beets-flask/blob/main/docs/roadmap.md) incluye el editor de biblioteca como trabajo futuro. También deja para más adelante incorporar bibliotecas que no se crearon con beets, y avisa de lentitud al importar cientos de carpetas de una vez. Tampoco tiene usuarios.

Sirve como referencia de diseño y se puede reutilizar código, respetando su licencia. Antes de empezar, comprueba si el editor ya se ha publicado: si es así, vuelve a valorar esta decisión.

## 6. Seguridad

**Objetivo:** que robar una contraseña o infectar un equipo de la casa no baste para borrar o cifrar la biblioteca, y que, si ocurre, se pueda recuperar.

### Qué debe hacer la aplicación
- Ser la única vía de escritura para las personas. Nadie necesita entrar en la carpeta SMB para subir o editar.
- Entrar solo a través de HA (ingress). No publicar puertos en la red y rechazar toda conexión que no venga del proxy de HA.
- Comprobar los permisos en el servidor en cada petición, no solo ocultar botones.
- No reconocer a ningún administrador si el Supervisor es anterior al 2026.10.4 o no se sabe cuál es: los anteriores dejan pasar los grupos que dice el navegador.
- No pedir, guardar ni mostrar la contraseña del NAS: la carpeta la monta HA.
- Pedir solo los permisos imprescindibles: `media` con escritura, perfil AppArmor propio, y sin `full_access`, `privileged` ni acceso a la red del equipo.
- No salir nunca de la carpeta de la biblioteca: validar rutas, nombres y enlaces simbólicos.
- Tratar como no fiable todo archivo subido: comprobar el tipo real, limitar tamaños, descomprimir con límites y analizar el audio y las imágenes con tiempo máximo.
- Mostrar etiquetas y letras como texto, nunca como HTML. Proteger los cambios frente a peticiones de otras páginas (CSRF).
- Si se admite buscar una imagen por dirección web, bloquear las direcciones internas de la casa.
- Borrar significa mover a la papelera. Vaciarla es solo para administradores de la música o de HA, y durante los primeros 7 días solo para los de HA.
- Detenerse y avisar ante un número anómalo de cambios o borrados: más de 1000 archivos cambiados o 500 retirados por una persona en una hora, sin contar a los administradores de HA. Lo reanuda un administrador de HA.

### Qué hay que configurar fuera de la aplicación
Son recomendaciones para quien instala, y deben aparecer en la guía. La aplicación no puede garantizarlas.

- **Cuenta de HA limitada a la carpeta de música.**
- **Otras dos cuentas:** una de solo lectura para Music Assistant y la de administración, que no se usa en ningún equipo a diario.
- **SMB 3** con cifrado obligatorio en esa carpeta, sin invitados y con SMB 1 desactivado. HA no tiene una opción propia para el cifrado: comprobar que conecta cuando lo exige el NAS.
- **Cortafuegos del NAS:** SMB de la carpeta de música solo desde Home Assistant. Las reglas del router no filtran entre equipos de la misma VLAN.
- **NAS y Home Assistant sin abrir a Internet:** acceso exterior solo por VPN.
- **Instantáneas** del NAS que las cuentas anteriores no puedan borrar, y **otra copia** en un disco o equipo distinto, desconectada o con otras credenciales. Un RAID no es una copia de seguridad.
- **Las copias de Home Assistant no bastan:** cubren la aplicación, su historial y sus datos, pero no la música que está en el NAS.
- **Probar la recuperación** antes de usar la biblioteca real.

### Riesgos que quedan
- **Una copia en un destino siempre conectado puede perderse junto con la biblioteca** si alguien controla HA. La función de copias no sustituye a tener una desconectada.
- **Quien controle Home Assistant puede escribir en la biblioteca.** Cualquier aplicación de HA con permiso de escritura en `media` también, incluida Music Assistant. La cuenta de solo lectura solo protege si MA usa su propia conexión SMB y no `/media`.
- **La aplicación Samba de HA puede volver a compartir `/media`**, y con ella la biblioteca. No compartir esa carpeta, o quitar la aplicación si no se usa.
- La papelera y el historial no protegen frente a quien entre directamente en el NAS. Para eso están las instantáneas y la otra copia.

## 7. Datos ya comprobados

**beets-flask 2.0.0**
- Ignora los `.m4a`: faltan en `AUDIO_EXTENSIONS`, en `backend/beets_flask/utility.py`. Se resolvió añadiéndolo; convendría proponerlo al proyecto original.
- Solo admite `copy`, no `move`. El original queda en la entrada hasta que se borra.
- La web sube archivos, no carpetas.
- No tiene usuarios ni contraseña, e incluye un terminal web que se puede desactivar.
- Vigila las carpetas por sondeo, así que no depende de avisos del sistema de archivos.
- En Docker, y con un MusicBrainz simulado, funcionaron la importación automática de M4A, la espera de un álbum dudoso, un ZIP con archivos de macOS subido por la web y la importación de FLAC sin buscar.
- No se comprobó si funciona dentro de ingress.

**beets 2.15.0**
- Al copiar, da error si el destino existe, salvo que se le pida reemplazar.
- `duplicate_action: remove` y `upgrade` pueden sustituir archivos existentes. **No usarlos.**
- El complemento `lyrics` admite LRCLIB y letras sincronizadas (`synced: yes`). Por defecto usa además Google, Genius y lrcmux: dejar solo `lrclib`.
- `Item.write()` escribe todos los campos que conoce, no solo los cambiados. Guardar con MediaFile sin más pierde etiquetas en MP3 con ID3 2.2 o 2.3.
- Al indexar lo existente, no copiar, mover ni escribir, y desactivar los complementos que escriben (`fetchart`, `embedart`, `lyrics`, `scrub`).

**Home Assistant**
- Las carpetas de red se montan como root: un proceso con otro usuario puede no tener permiso para escribir. Confirmar en el equipo real.
- Ingress envía `X-Remote-User-Id`, `X-Remote-User-Name`, `X-Remote-User-Display-Name` y `X-Remote-User-Groups`. La última está en el código del Supervisor 2026.12.4, pero no en su documentación: **confirmarla en la fase 0** con un administrador y un usuario normal. Si no llega, aplicar la alternativa de «Usuarios y permisos». Las cabeceras solo son fiables si se rechaza lo que no venga del proxy, `172.30.32.2`.
- Usar `panel_admin: false` para que entren usuarios no administradores.
- Los nombres actuales de las carpetas son `app_config` y `local_apps`.

**Music Assistant 2.11**
- La orden de sincronizar es `music/sync` y la de actualizar un elemento, `music/refresh_item`. Requieren permisos sobre la biblioteca. La integración de HA no ofrece una acción equivalente.
- Recomienda `Artista/Álbum` y la etiqueta de artista del álbum.
- Ignora carpetas que empiezan por guion bajo. En SMB omite nombres con emojis o ciertos caracteres especiales.

## 8. Fases

### Fase 0. Comprobar la base
Prototipo desechable, sin interfaz cuidada.
**Terminada cuando:** un informe breve confirma, con pruebas, que:
- la web funciona dentro de HA y recibe un álbum de 1 GB;
- distingue a un administrador de un usuario normal de HA, y una cabecera falsificada por el navegador no da permisos;
- beets indexa una biblioteca ajena montada en solo lectura;
- se cambian etiquetas, carátula y letra en FLAC, M4A y MP3 sin alterar el audio ni perder etiquetas desconocidas.

### Fase 1. Ver la biblioteca e importar sin riesgo
Índice, búsqueda, subida, identificación, espera, duplicados y completar álbumes.
**Terminada cuando:**
- Tras importar 20 álbumes de ejemplo, los archivos previos conservan la misma suma de comprobación.
- Dos subidas simultáneas del mismo álbum no producen pérdidas ni mezclas.
- Cortar el proceso a mitad no deja álbumes incompletos visibles.
- Completar un álbum, cortarlo a mitad y deshacerlo no cambia ninguno de los archivos que ya tenía.
- Con la biblioteca desmontada, no se escribe nada.
- Se rechazan un ZIP con rutas maliciosas o tamaño desmedido, un archivo disfrazado de audio y una conexión que no venga de HA.

### Fase 2. Editar
Carpetas, datos, carátulas, fotos de artista y letras, tanto antes de importar como en lo ya cargado.
**Terminada cuando:**
- Editar un álbum solo cambia sus archivos y los campos elegidos.
- El audio decodificado es idéntico antes y después.
- Deshacer recupera las etiquetas, la imagen y la letra anteriores.
- Cortar el proceso durante el guardado no deja ningún archivo dañado.
- Se puede crear, renombrar y mover una carpeta, y deshacerlo, sin perder ni sobrescribir archivos.
- Se ha comprobado si mover un álbum afecta a los favoritos y listas de Music Assistant. Si es así, la vista previa lo avisa.

### Fase 3. Varias personas y Music Assistant
**Terminada cuando:** una persona nueva solo puede consultar, cada nivel puede hacer solo lo que indica la tabla, un administrador de la música no puede cambiar permisos ni siquiera llamando a la API, el historial muestra quién hizo cada cambio y MA muestra los cambios sin esperar a su sincronización periódica.

### Fase 4. Copias de seguridad
**Terminada cuando:**
- Tras vaciar una biblioteca de ejemplo, la copia completa la recupera con las mismas sumas de comprobación.
- La copia ligera recupera etiquetas, carátulas y letras, incluso de archivos renombrados.
- Se rechaza una copia dañada sin cambiar nada.
- Una restauración interrumpida se completa al repetirla.
- La copia completa se puede abrir y escuchar sin la aplicación.

### Fase 5. Uso real
Instalación, guía breve y prueba con una **copia** de parte de la biblioteca antes de usar la real.
**Terminada cuando:** la guía incluye la configuración de seguridad, se ha recuperado un álbum desde la copia de seguridad, y se han importado, editado y deshecho cambios en un álbum real.

### Pedido para la 0.1.0.dev7

Plan aprobado y hecho.

- Mostrar en la pantalla cuánto ocupa la aplicación en el disco de Home Assistant y cuánto queda libre.
- Avisar de los álbumes que llevan mucho tiempo en espera. Solo avisar: no se borra nada solo, porque puede ser la única copia.
- Retirar lyrics.ovh. No publica condiciones y, cuando LRCLIB no tiene la letra, la saca de páginas web como Genius o AZLyrics, y eso no se admite aquí. Las letras ya guardadas no se tocan.
- fanart.tv: enlazar su web junto a sus carátulas, e indicar en el historial cuáles se pusieron al importar.
- Avisar antes de activar fanart.tv: qué datos se envían, que la clave es personal, límites de uso, de quién son los derechos y enlace a las condiciones.
- Un apartado en la guía con todo lo anterior y la fecha de revisión.

Condiciones leídas enteras el 30 de diciembre de 2026. Las pueden cambiar, así que se revisan antes de cada versión que toque estos servicios.

**[API de fanart.tv](https://fanart.tv/get-an-api-key/)** y **[condiciones](https://fanart.tv/terms-and-conditions/)**. Se mantiene. Además de lo anterior:

- La clave personal se puede usar sola, sin otra de la aplicación: lo dice la documentación de su API (versión 3.2, leída el 30 de diciembre de 2026). Falta probarlo con una clave de verdad.
- Decir que no tiene los derechos de las imágenes, que las suben sus usuarios, que el uso comercial tiene condiciones aparte y que el correo de la cuenta tiene que estar al día.
- No descargar en masa: solo la carátula que haga falta. Para elegir, miniaturas.

### Pedido para la 0.1.0.dev8

Plan aprobado y hecho.

- Retirar el segundo servicio de datos, y todo lo que lo nombre, para que no haya dudas legales al publicar la aplicación. No tocar las canciones.
- fanart.tv: enviar la clave solo como personal, usar miniaturas para elegir, decir de quién son los derechos de cada imagen y enlazar la página donde se consigue la clave.
- Quitar de la imagen los complementos de beets que no se usan.

### Pedido para la 0.1.0.dev9

Plan aprobado y hecho: compartir álbumes y canciones. Los requisitos están en el apartado 3, «Compartir».

### Pedido para la 0.1.0.dev10

Hecho: quitar los avisos al compartir y dejar solo la copia del enlace.

Hecho: rediseño de la interfaz para móvil y ordenador. De tres propuestas se eligió la B, «Mesa de trabajo»:

- **Ordenador:** la lista se queda al lado del álbum. Con 1180 píxeles o más se añade la de artistas. **Móvil** (menos de 860): una pantalla cada vez, con las acciones abajo.
- Un menú con todas las secciones, en lugar de la fila de pestañas. **Subir** e **Importaciones** se unen en **Añadir**.
- Un álbum tiene pestañas para canciones, datos y letras. Al editar se ve el valor anterior y cuántos cambios hay sin guardar.
- Ante un posible duplicado no hay ninguna opción marcada, y no se puede seguir sin elegir.
- Solo cambia la pantalla. El servidor, los permisos y las reglas son los mismos. La letra, IBM Plex Sans, va dentro de la aplicación.

### Pedido para la 0.1.0.dev11

Hecho: la cola a la vista. De tres propuestas se eligió la A, un anillo en la barra superior, en todas las pantallas:

- El número son los cambios que faltan por terminar; un cambio de varias partes cuenta como uno. El anillo es el avance del que está en marcha.
- Al pulsarlo se ve la cola en el orden real: lo que está en marcha, lo que va después, lo que está parado y lo terminado en los últimos 15 minutos.
- Entran los cambios de la biblioteca y lo que se deshace, y además las copias y la lectura. Quedan fuera las subidas que se identifican o esperan una decisión.
- Lo ven todos los niveles. Sin permiso para abrir un trabajo, se ve sin enlace y sin sus mensajes. Lo que ha detenido el freno solo lo ven su autor y los administradores.
- El servidor solo añade una lectura, `/api/queue`. No cambian el orden de la cola, los permisos ni la forma de guardar.

### Pedido para la 0.1.0.dev12

Hecho: archivos con problemas. Una canción ilegible bloqueaba la edición de todo su álbum:

- **No bloquea a las demás.** Se puede editar el resto, cambiar el género y volver a identificar. La que falla sale aparte, con su causa.
- **Lista de archivos con problemas**, que incluye los que beets no llega a indexar. Se revisa todo una vez, poco a poco, y después solo lo que cambia. Lo ven todos los niveles que pueden editar.
- **Reparar:** se trabaja con una copia fuera de la biblioteca, con ffmpeg y sin recodificar. Se compara el sonido descodificado y la duración con los del original. Si no coincide, hace falta una confirmación expresa.
- **Prioridad de las etiquetas:** las que se leen en el archivo, las que recuerda el índice, las que ve ffmpeg y, para el título, el nombre del archivo.
- **Sustituir** por una copia subida, que se comprueba como cualquier archivo no fiable, y **llevar a la papelera**.
- La original siempre va a la papelera y se puede recuperar. Al deshacer, la copia que se quita también va a la papelera, no se borra. Si alguien la había editado después, se pide confirmación.
- Lo que se sabía de una canción que ya no se puede leer se guarda aparte, porque la siguiente lectura de la biblioteca lo olvidaría.
- Reparar, sustituir y llevar a la papelera exigen el nivel de administrador de la música.
- En Music Assistant, un cambio de extensión se trata como un cambio de nombre, para no romper las listas de reproducción.

Hay M4A que suenan bien y no se pueden editar: los divididos en trozos y los que tienen datos sobrantes al final. La aplicación no los modifica directamente, porque no puede garantizar que el audio quede intacto.

### Pedido para la 0.1.0.dev13

Hecho: los géneros en Music Assistant. Un género solo mostraba canciones, sin álbumes ni artistas. Las etiquetas estaban bien. Comprobado con Music Assistant 2.11.3:

- El género de los archivos solo se pone en las canciones. Pasa a álbumes y artistas si se activa una opción de la carpeta, que viene apagada, y solo si no tienen géneros propios.
- Music Assistant trae géneros traducidos, y no siempre reconoce el nombre en español. Su «Clásica» y la de las canciones quedan como dos géneros.
- La aplicación **lo mira y avisa** en «Géneros» a quien administra la música, con los pasos para arreglarlo. No cambia nada en Music Assistant: ni la opción ni los géneros.
- Los duplicados se buscan con los nombres en español que da el propio Music Assistant, sin una lista guardada aquí. Se comparan sin acentos, mayúsculas ni el «Música» del principio.
- Lo que no se puede saber no se avisa.

### Pedido para la 0.1.0.dev14

Hecho:

- **Ordenar por incorporación.** La fecha que guarda beets cambia al volver a leer, así que la aplicación anota la suya por archivo, en sus datos. Un álbum tiene la de su canción más antigua. Va con el archivo al moverlo, y las canciones que se añaden a un álbum toman la de ese álbum. Al deshacer una importación que sustituía a otra, vuelve la anterior.
- **Primera vez:** los álbumes importados toman la fecha de su importación. Los demás, la del archivo más antiguo. No hace falta volver a leer la biblioteca.
- **Último álbum importado** en la barra de arriba, con enlace. Lo ven todos los niveles. Si se deshace o va a la papelera, sale el anterior.
- **Avisos de lo que no se ha podido hacer:** se quitan solos si otro cambio posterior hace lo mismo en todos esos archivos y sale bien, o si se han sustituido o ya no existen. En una edición, lo mismo es cambiar al menos los mismos campos. Mover el álbum no los quita: se buscan los archivos con su nombre nuevo. Si los archivos ya faltaban cuando falló, el aviso se queda hasta aceptarlo. Con la biblioteca desmontada no se da nada por resuelto. Cada persona puede aceptar los suyos, y vale en todos sus dispositivos. El historial no cambia. Lo que está parado no se puede aceptar, porque sigue pendiente.

### Revisión para publicar (0.1.0.dev15)

- Revisión de seguridad de todo el código, con sus arreglos.
- Fuera el código sin uso y la opción `fetch_missing`.
- Portada, manual completo, política de seguridad y ficha del repositorio.
- La aplicación se identifica ante MusicBrainz y LRCLIB con la página del proyecto, que se pone en `PROJECT`, en `app/mlm/__init__.py`.

## 9. Preguntas abiertas

Pregunta por ellas cuando afecten a la fase en curso. Entre paréntesis, lo que se asume mientras tanto.

1. ¿Pueden todos editar, sustituir y deshacer? (Según la tabla de «Usuarios y permisos»)
2. ¿Seguirá alguien modificando la misma carpeta con Música u otro programa? (No; si ocurre, hay que actualizar el índice periódicamente)
3. ¿En qué formatos está la biblioteca actual y cuántos álbumes tiene? (Mezcla de FLAC, M4A y MP3)
4. ¿Se publicará el código? ¿Con qué licencia? (Decidido: sí, con licencia AGPL 3 o posterior)
5. ¿Cuánto tiempo se guardan los datos para deshacer? (90 días)
6. ¿Se quieren también valoraciones y ajustes de reproducción, como en Música? (No)
7. ¿Dónde se guardará la copia completa y cuánto ocupa la biblioteca? (Destino de red configurable; descarga por álbum o artista)
8. ¿Puede dejar todo el mundo de escribir por SMB en la carpeta de música? (Sí)

## 10. Fuentes

- [beets](https://beets.readthedocs.io/) y su [complemento de letras](https://beets.readthedocs.io/en/stable/plugins/lyrics.html)
- [beets-flask](https://beets-flask.readthedocs.io/)
- [Aplicaciones de Home Assistant](https://developers.home-assistant.io/docs/apps/presentation)
- [Archivos locales en Music Assistant](https://www.music-assistant.io/music-providers/local-files/)
- [Catálogo comunitario de Music Assistant](https://github.com/music-assistant/community-catalog) y [sus reglas](https://github.com/music-assistant/.github/blob/main/COMMUNITY_CATALOG_RULES.md)
- [fre:ac](https://github.com/enzo1982/freac)
