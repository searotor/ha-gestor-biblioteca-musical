# Registro de cambios

Todas las versiones son experimentales.

## 0.1.0.dev15 (01-01-2027)

### Seguridad

Una revisión completa antes de publicar el código encontró estos problemas:

- **Hace falta el Supervisor 2026.10.4 o posterior para administrar.** Con uno anterior, cualquier usuario de Home Assistant podía hacerse pasar por administrador de la aplicación. Ahora, con uno antiguo o desconocido, nadie puede administrar, y se avisa en la pantalla.
- El espacio libre se reparte entre todo lo que se está subiendo. Antes, varias sustituciones a la vez podían gastar la reserva del disco.
- Un ZIP con muchos álbumes ya no se salta el máximo de 100 en espera por persona.
- La copia ligera ya no incluye en su historial lo que solo ven los administradores de Home Assistant.

### Cambios

- Se ha quitado código sin uso y una opción antigua que ya no hacía nada.
- La guía es ahora un manual completo, con índice.

## 0.1.0.dev14 (31-12-2026)

### Nuevo

- **Ordenar por fecha de incorporación.** En **Biblioteca**, con **Añadido**: primero lo último, y al pulsarlo otra vez, al revés. La fecha se conserva al editar, mover, reparar o volver a leer. Lo que ya estaba en la carpeta usa la fecha de su archivo más antiguo, que es aproximada.
- **El último álbum, en la barra de arriba.** Su carátula lleva al último que alguien ha importado con la aplicación.
- **Entendido.** En la cola, un aviso de algo que no se ha podido hacer se puede quitar, uno a uno o todos. Sigue en **Historial**.

### Correcciones

- **La advertencia de la cola se quita sola si el problema se ha corregido**: cuando el mismo tipo de cambio sale bien después en esos archivos, o cuando se han sustituido o ya no están. Antes se quedaba 24 horas.
- Lo que ya has visto en la cola vale para todos tus dispositivos. Antes había que verlo en cada navegador.

## 0.1.0.dev13 (31-12-2026)

### Nuevo

- **Aviso cuando Music Assistant no reparte bien los géneros.** Sale en **Géneros**, para los administradores de la música, si está puesta la clave de Music Assistant. Dice cómo arreglarlo en dos casos: cuando los álbumes y los artistas no reciben el género de sus canciones, y cuando tiene un mismo género por duplicado, como «Clásica». La aplicación no cambia nada en Music Assistant.
- En la guía, un apartado sobre los géneros en Music Assistant.

## 0.1.0.dev12 (31-12-2026)

### Nuevo

- **Archivos con problemas.** Una lista con los archivos que no se pueden leer bien y qué le pasa a cada uno: está dañado, cortado o vacío, por dentro es de otro tipo, o suena bien pero está montado de una forma que no permite cambiar sus datos. Incluye los que no aparecían en ningún álbum.
- **Reparar.** La aplicación analiza el archivo y prepara una copia arreglada aparte, sin volver a comprimir el sonido. Comprueba si suena igual y si falta algo, y puedes escuchar las dos antes de decidir. Se puede hacer con varios a la vez.
- **Sustituir** un archivo con problemas por otra copia que subas, o llevarlo a la papelera.
- Todo ello se puede deshacer, y solo lo puede hacer un administrador de la música.

### Cambios

- El reproductor reconoce qué hay dentro del archivo, aunque su extensión no sea la que le corresponde.

### Correcciones

- **Una canción que no se puede leer ya no impide editar el resto del álbum**, ni volver a identificarlo, ni cambiarle el género. Antes salía «No se puede leer» y no se podía hacer nada.

## 0.1.0.dev11 (31-12-2026)

### Nuevo

- **La cola, a la vista desde cualquier pantalla.** Mientras se guarda algo hay un anillo en la barra de arriba. El número son los cambios que faltan por terminar, y el anillo se llena según avanza el que está en marcha. Al acabar sale una marca verde. Si algo se para o no se ha podido hacer, sale una exclamación.
- Al pulsar el anillo se abre la **cola**: lo que está en marcha, lo que va después y lo que ha terminado hace poco, con quién lo pidió. Incluye las copias y la lectura de la biblioteca.

### Cambios

- La pantalla se pone al día nada más guardar, y cada dos segundos mientras haya algo en marcha.
- **Historial** dice también qué va después y qué está parado.

### Correcciones

- Con varias pantallas abiertas en un equipo lento, guardar un cambio podía obligar a leer otra vez toda la biblioteca.

## 0.1.0.dev10 (31-12-2026)

### Nuevo

- **Diseño nuevo**, para móvil y para ordenador. En un ordenador, la lista de álbumes se queda al lado del que abres. En un móvil, las acciones del álbum están abajo, cerca del pulgar.
- Al editar, debajo de cada dato que cambias se ve el de antes, y una barra dice cuántos cambios hay sin guardar.
- El reproductor tiene pausa, posición y volumen.

### Cambios

- Las secciones están en un menú, que se abre con el nombre de la sección, arriba a la izquierda. **Subir** e **Importaciones** se unen en **Añadir**.
- Si un álbum puede estar repetido, no hay ninguna opción marcada de antemano.
- **Compartir** solo copia el enlace. Se quitan los avisos al móvil a través de Home Assistant, con sus opciones, porque eran engorrosos de configurar. Si creaste la automatización, ya puedes borrarla. Home Assistant conserva las opciones antiguas, con la clave del aviso, hasta que guardes la configuración de la aplicación: ábrela y pulsa **Guardar** una vez.

## 0.1.0.dev9 (31-12-2026)

### Nuevo

- **Compartir** un álbum o una canción. El enlace abre la aplicación móvil de Music Assistant y la música suena en ese teléfono. No da acceso a nada: solo sirve a quien ya tiene la sesión iniciada en el servidor de casa. Hacen falta la clave de Music Assistant y su aplicación móvil 1.0 o posterior.
- **Avisar a alguien de casa**, con una notificación en su móvil. Es opcional: lo configura un administrador de Home Assistant, con la automatización que hay en la guía.

### Correcciones

- Al cambiar la carátula de un álbum con un paréntesis o un guion en el título, como «Mar (Deluxe Edition)», Music Assistant no se enteraba.

## 0.1.0.dev8 (30-12-2026)

### Nuevo

- Al elegir una carátula de fanart.tv se dice de quién son los derechos, si consta, con un enlace a su origen.
- En **Configuración** hay un enlace para conseguir la clave personal de fanart.tv.

### Cambios

- **Los datos de los discos vienen solo de MusicBrainz.** Se ha retirado el otro servicio de datos que se podía activar. Su clave y lo que hubiera encontrado se borran al actualizar. Los álbumes en espera siguen en espera, y las canciones no cambian.
- Al buscar carátulas en fanart.tv se descargan miniaturas. La imagen entera solo se descarga al elegirla.
- La clave de fanart.tv se envía solo como clave personal.
- La aplicación ya no incluye los complementos de beets que no usa.

## 0.1.0.dev7 (30-12-2026)

### Nuevo

- **Espacio:** una pantalla dice cuánto ocupa la aplicación en el disco de Home Assistant, en qué y de quién es lo que está en espera. Avisa si quedan menos de 3 GB libres.
- **Álbumes olvidados:** se avisa de los que llevan más de una semana en espera. No se borra ninguno.
- **Condiciones de fanart.tv:** se leen y se aceptan antes de activarlo. Si ya lo usabas, sigue funcionando y se te pide aceptarlas.
- El historial dice de qué servicio es la carátula puesta al importar.

### Cambios

- **Retirado lyrics.ovh**, porque saca las letras de páginas web. Las letras ya guardadas no cambian.
- Si se desconecta la biblioteca, el aviso sale en unos segundos, aunque se esté esperando a un servicio.

### Corregido

- Con un servicio caído y muchas conversiones, los álbumes en espera quedaban bloqueados.
- Las listas de Music Assistant no se arreglaban si estaba apagado, si una no se podía leer o si se movía otra carpeta a la vez.
- Si la carpeta de red no dejaba escribir, la importación se reintentaba sin fin.

## 0.1.0.dev6 (30-12-2026)

### Nuevo

- **Extraer el audio de los vídeos**, uno a uno o todos los de un álbum, para escucharlos en Music Assistant. Crea una canción junto al vídeo, con sus datos, y el vídeo no cambia. El sonido se copia tal cual si es AAC, ALAC, MP3 o FLAC. Si no, se avisa y se convierte a M4A.
- **Cambiar la extensión** de los vídeos M4V y MOV a `.mp4`, para que Music Assistant los añada. No crea otro archivo.
- **Importar vídeos**, solos, con las canciones de un álbum o en un ZIP. Al subirlos se puede pedir que se extraiga también su audio.
- **Listas de reproducción de Music Assistant:** al mover o renombrar carpetas, y al deshacerlo, se ponen al día solas.
- Este registro de cambios.

### Cambios

- Los originales de los archivos convertidos solo los puede llevar a la papelera un administrador de la música.
- Si un servicio de información está saturado, se insiste unos diez minutos. Mientras tanto puedes decidir tú.
- Music Assistant recibe también el aviso tras convertir archivos y tras cambiar géneros.

### Corregido

- El registro anotaba un error cada vez que se dejaba de escuchar una canción.

## 0.1.0.dev5 (30-12-2026)

### Nuevo

- **Escuchar canciones y ver vídeos** en el navegador, sin convertirlos.
- **Vídeos** en la biblioteca, con su icono. Se pueden editar los datos de MP4, M4V y MOV.
- **Géneros:** se eligen de una lista, y hay una pantalla para crear, renombrar, unir y eliminar.
- Al volver de un álbum, la lista sigue donde estaba.

### Cambios

- Se explica qué pasa cuando un servicio de información no responde.
- El registro dice cuándo empieza la aplicación y si se le pide parar.

## 0.1.0.dev4 (30-12-2026)

### Nuevo

- **Más servicios de información:** fanart.tv y lyrics.ovh, además de los que había. Se elige cuáles se usan y en qué orden.
- **Convertir archivos** de otros formatos, como WAV, Ogg o WMA, a FLAC o M4A. Se revisan antes, y el original no se toca.
- Pantalla de **Configuración** para los administradores de Home Assistant.

### Cambios

- Mientras se guarda un álbum se avisa y nadie más puede editarlo.
- La búsqueda de muchas letras respeta el límite de LRCLIB, y no se pierde lo encontrado si algo falla.

## 0.1.0.dev3 (30-12-2026)

### Nuevo

- **Ordenar y filtrar** la biblioteca por artista, título, año y género.
- Icono, y licencia AGPL 3 o posterior, con el código disponible en la aplicación.
- Freno para quien pide demasiados cambios en poco tiempo.

### Cambios

- La papelera muestra qué contiene cada carpeta y es más fácil de recuperar.
- Mejoras de seguridad tras tres auditorías.

## 0.1.0.dev2 (30-12-2026)

- Barra de progreso mientras se lee la biblioteca.

## 0.1.0.dev1 (28-12-2026)

Primera versión instalable.

- **Importar** álbumes con metadatos, carátula y letras, también por partes. Lo dudoso queda en espera.
- **Editar** datos, carátulas, fotos de artistas y letras. Todo se puede deshacer.
- **Buscar**, y organizar carpetas, con papelera.
- **Copias de seguridad** ligera y completa, descarga y restauración.
- Permisos por persona, y aviso opcional a Music Assistant.
