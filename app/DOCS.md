# Gestor de biblioteca musical

**Manual de uso.** Importa álbumes en una biblioteca compartida, sin tocar lo que ya hay en ella. También edita sus datos, carátulas y letras, ordena sus carpetas y hace copias de seguridad.

> Versión experimental. Pruébala con una carpeta de prueba o con una **copia** de tu música, nunca con el original.

**Contenido**

- [Primeros pasos](#primeros-pasos)
- [Opciones](#opciones)
- [Moverse por la aplicación](#moverse-por-la-aplicación)
- [Buscar y ordenar](#buscar-y-ordenar)
- [Escuchar canciones y ver vídeos](#escuchar-canciones-y-ver-vídeos)
- [Quién puede hacer qué](#quién-puede-hacer-qué)
- [Configuración](#configuración)
- [Importar un álbum](#importar-un-álbum)
- [Editar](#editar)
- [Historial](#historial)
- [Si se piden muchos cambios en poco tiempo](#si-se-piden-muchos-cambios-en-poco-tiempo)
- [Archivos en otros formatos](#archivos-en-otros-formatos)
- [Archivos con problemas](#archivos-con-problemas)
- [Carpetas y papelera](#carpetas-y-papelera)
- [Copias de seguridad](#copias-de-seguridad)
- [Music Assistant](#music-assistant)
- [Compartir un álbum o una canción](#compartir-un-álbum-o-una-canción)
- [Espacio en Home Assistant](#espacio-en-home-assistant)
- [Si algo falla](#si-algo-falla)
- [Límites conocidos](#límites-conocidos)
- [Actualizar y desinstalar](#actualizar-y-desinstalar)
- [Palabras que se usan](#palabras-que-se-usan)
- [Privacidad](#privacidad)
- [Derechos sobre la música](#derechos-sobre-la-música)
- [Licencia](#licencia)

## Primeros pasos

1. **Prepara la carpeta.** En Home Assistant, en **Configuración > Sistema > Almacenamiento**, añade la carpeta de red de tu música con uso **Multimedia**. Si la llamas `musica`, quedará en `/media/musica`.
2. **Dile a la aplicación dónde está.** En la pestaña **Configuración** de la aplicación, escribe esa ruta y guarda. Tiene que ser la carpeta montada, no una de dentro.
3. **Inicia la aplicación** y activa **Mostrar en el panel lateral**. La primera vez lee toda la biblioteca. Puede tardar varios minutos, y hasta que termine no se importa nada. No cambia ningún archivo.
4. **Da permisos.** Pide a cada persona que entre una vez. Después, en **Configuración > Permisos**, dentro de la aplicación, elige su nivel.
5. **Prueba con un álbum:** impórtalo, cambia un dato y deshazlo desde **Historial**.
6. **Haz una copia** antes de usarla en serio. Consulta **Copias de seguridad**.

Hace falta Home Assistant OS en un equipo x86-64 y el Supervisor 2026.10.4 o posterior. La guía de instalación del repositorio, `docs/INSTALACION.md`, explica además cómo preparar el NAS y proteger tu música.

## Opciones

Se cambian en Home Assistant, en la pestaña **Configuración** de la aplicación. Al guardar hay que reiniciarla.

| Opción | Para qué sirve | De serie |
|---|---|---|
| `library_path` | Carpeta de la biblioteca, dentro de `/media` | `/media/musica` |
| `auto_import_threshold` | Parecido mínimo, en %, para importar sin preguntar. Con 100 solo se importan solas las coincidencias perfectas | 90 |
| `max_upload_mb` | Tamaño máximo de una subida, hasta 20480 (20 GB) | 2048 |
| `max_files` | Archivos por subida, hasta 5000 | 500 |
| `undo_days` | Días para poder deshacer una edición | 90 |
| `lyrics_files` | Guardar las letras también en un archivo `.lrc` | Sí |
| `backup_path` | Carpeta de las copias completas, por ejemplo `/media/copias`. Mejor en otro equipo o disco | Vacía |
| `backup_days` | Días entre copias completas automáticas. Con 0, solo cuando alguien las pida | 0 |
| `backup_keep` | Cuántas copias completas se conservan, hasta 30 | 3 |
| `music_assistant_url` | Dirección de Music Assistant. La de serie sirve si es una aplicación de este Home Assistant | La de su aplicación |
| `music_assistant_token` | Clave de Music Assistant. Ver **Music Assistant** | Vacía |

Los permisos y los servicios de información se eligen dentro de la aplicación, en **Configuración**.

## Moverse por la aplicación

Pulsa el nombre de la sección, arriba a la izquierda, para abrir el **menú** con todas las demás. El número al lado son los álbumes que esperan una decisión. A los administradores de Home Assistant les cuenta también las personas nuevas y las condiciones por aceptar. Lo que más se usa está siempre a mano: buscar y **Añadir**.

- **En un ordenador**, la lista de álbumes se queda al lado del que abres. Con la ventana ancha se ve también la de artistas.
- **En un móvil** se ve una cosa cada vez. La flecha de arriba vuelve a la lista. El buscador y los filtros se abren con sus botones, y lo que se puede hacer con un álbum está abajo.
- Un álbum tiene tres pestañas: **Canciones**, **Datos y carátula** y **Letras**. Con **Consulta** solo se ven las canciones.
- El botón de los tres puntos, en un álbum o una canción, reúne el resto de acciones.

Los colores claros u oscuros siguen los de tu dispositivo.

### La cola: qué se está haciendo

Los cambios se guardan de uno en uno. Mientras quede alguno hay un **anillo** en la barra de arriba, en todas las pantallas:

- El **número** son los cambios que faltan por terminar. Renombrar un género en 13 álbumes cuenta como uno.
- El anillo **se llena** según avanza el cambio en marcha. Si es corto y no tiene partes, gira.
- Una **marca verde** dice que todo ha terminado, y desaparece sola.
- Una **exclamación** dice que algo se ha parado, o que algo que pediste en las últimas 24 horas no se ha podido hacer o deshacer, o se ha quedado a medias. En el primer caso sigue hasta que se resuelve. En el segundo, hasta que abres la cola y lo ves, en cualquiera de tus dispositivos.
- En **No se ha podido**, cada aviso se quita solo si después haces lo mismo con esos archivos y sale bien, o si los has sustituido o ya no están. Mover el álbum no lo quita. También puedes quitarlo tú con **Entendido**. No cambia ningún archivo, y sigue en **Historial**.

Púlsalo para ver la **cola**, en el orden en que se hará. Los cambios sueltos pasan delante de los largos, como un cambio de género o una conversión, que siguen después donde estaban. Pulsa uno para abrirlo: en los largos puedes **Cancelar lo que queda**, si tu nivel te lo permite. También salen las copias y la lectura de la biblioteca, que no cambian tu música.

Todos ven la cola. Los álbumes que has subido y esperan una decisión no están ahí, sino en **Añadir**.

## Buscar y ordenar

En **Biblioteca** el buscador mira título, artista, año y género, con hasta 8 palabras. Además puedes **ordenar** por artista, título, año (los más recientes o los más antiguos primero), género o **Añadido**, que es cuándo llegó cada álbum, y **filtrar** por género y por años.

Al volver de un álbum, la lista sigue donde la dejaste, con la misma búsqueda y los mismos filtros. Si pulsas **Biblioteca** en el menú, empieza desde arriba.

La fecha de **Añadido** es la de su importación. Si el álbum ya estaba en la carpeta, es la de su archivo más antiguo, así que es aproximada. Si lo copias a la carpeta por otro medio, es la del día en que la aplicación lo encuentra; también si le cambias el nombre o lo mueves fuera de la aplicación. Completar un álbum no la cambia.

La carátula que hay en la barra de arriba, junto a **Añadir**, lleva al **último álbum importado** con la aplicación, por cualquiera. En un móvil, mientras se guarda algo, su sitio lo ocupa el anillo de la cola.

## Escuchar canciones y ver vídeos

En un álbum, y también al editarlo, cada canción tiene un botón para escucharla. El reproductor sale abajo, con pausa y posición, pasa solo a la siguiente y sigue sonando mientras te mueves por la aplicación. Se para si sales de ella. Suena en tu navegador: para los altavoces de casa está Music Assistant.

Los vídeos llevan un icono al lado del nombre, y los álbumes que los tienen, otro en la lista. Pulsa el botón para verlos.

| Formato | Editar datos y carátula | Ver aquí |
|---|---|---|
| MP4, M4V, MOV | Sí, salvo alguno con una estructura poco habitual | Normalmente sí |
| MKV, WebM | No | Depende del navegador |
| AVI, MPG, WMV y otros | No | Casi nunca |

- La imagen no se convierte nunca, y los vídeos no cuentan como archivos en otros formatos.
- Uno sin datos sale con el nombre de su archivo y de su carpeta. Si está en la carpeta de un álbum, o dentro en una llamada `Vídeos`, `Extras` o parecida, sale en ese álbum.
- Editar un vídeo grande tarda, porque se copia entero dos veces para comprobarlo. Hace falta sitio en Home Assistant para esas dos copias mientras dura.

### Vídeos en Music Assistant

Music Assistant añade como canciones los MP4 y los MPG. Los M4V, MOV, MKV, WebM, AVI y WMV no los ve. En la página del álbum, debajo de las canciones, se dice qué pasa con cada vídeo y qué se puede hacer:

- **Extraer el audio**, de uno o de todos. Crea al lado una canción con el título, el artista, el álbum, el año, el género y la carátula. El vídeo no cambia. Si el sonido es AAC, ALAC, MP3 o FLAC se copia tal cual. Si no, se avisa y se convierte a M4A de alta calidad. Si ya hay una canción con ese nombre, se pregunta.
- **Cambiar a .mp4** la extensión de un M4V o un MOV. No crea otro archivo.
- **Completar sus datos**, si a un MP4 le faltan. Sin ellos, Music Assistant no lo pone en su álbum.

Todo se puede deshacer desde **Historial**. Un vídeo sin sonido, o con varias pistas, como los que tienen dos idiomas, no se puede extraer.

## Quién puede hacer qué

| Acción | Consulta | Usuario | Administrador de la música | Administrador de Home Assistant |
|---|---|---|---|---|
| Ver, buscar, escuchar canciones y ver vídeos | Sí | Sí | Sí | Sí |
| Compartir: copiar el enlace | Sí | Sí | Sí | Sí |
| Importar, editar, crear géneros y deshacer | No | Sí | Sí | Sí |
| Convertir archivos, extraer el audio de los vídeos y cambiar su extensión | No | Sí | Sí | Sí |
| Llevar a la papelera los originales de lo convertido | No | No | Sí | Sí |
| Reparar o sustituir archivos con problemas, y llevarlos a la papelera | No | No | Sí | Sí |
| Carpetas, papelera, sustituir álbumes, y renombrar, unir o eliminar géneros | No | No | Sí | Sí |
| Copias: hacer, descargar y restaurar | No | No | Sí | Sí |
| Borrar para siempre lo que lleva menos de 7 días en la papelera | No | No | No | Sí |
| Configuración: permisos, servicios y reanudar cambios detenidos | No | No | No | Sí |

Quien entra por primera vez empieza en **Consulta**. En **Configuración**, un administrador de Home Assistant le cambia el nivel. El cambio se aplica al momento y queda en el historial.

- Los administradores de Home Assistant pueden hacerlo todo. Si a alguien le quitas ese permiso en Home Assistant, lo conserva aquí hasta que abra una sesión nueva. Para que se aplique al momento, reinicia el Supervisor.
- Una tableta de pared, o cualquier sesión que use más de una persona, debería estar en **Consulta** y no ser administradora de Home Assistant.

Si abres un álbum que otra persona está editando, verás un aviso. Si las dos guardáis, la segunda recibe un error y no se pisa nada.

## Configuración

Solo la ven los administradores de Home Assistant. Reúne los permisos, qué se busca al importar y los servicios de información. La carpeta de la biblioteca se muestra, pero por seguridad solo se cambia en Home Assistant, en la pestaña **Configuración** de la aplicación. Ahí siguen también las carpetas de copias, la clave de Music Assistant y los límites.

### Servicios de información

| | Activados al instalar | Se pueden añadir |
|---|---|---|
| Datos de los discos | MusicBrainz | |
| Carátulas | Cover Art Archive | fanart.tv, con clave gratuita |
| Letras | LRCLIB | |

Con **Subir** y **Bajar** eliges a cuál se pregunta primero, si hay más de uno. **Comprobar** dice si responde.

- **Datos:** vienen solo de MusicBrainz. Si no tiene el disco, puedes corregir los datos a mano o importarlo con sus propias etiquetas.
- **Carátulas:** al importar se usa la primera que aparezca. Al buscar a mano ves las de todos, con el nombre del servicio. En las de fanart.tv se dice también de quién son los derechos, si consta.
- **Letras:** se prefieren las sincronizadas. Nunca son las de una grabación de otra duración.

#### Antes de usar fanart.tv

Necesitas una clave personal, que es gratuita. En **Configuración** hay un enlace para conseguirla. La clave es tuya, y al usarla aceptas sus [normas](https://fanart.tv/get-an-api-key/) y [condiciones](https://fanart.tv/terms-and-conditions/). La aplicación te las resume y te pide aceptarlas antes de activarlo. Queda anotado en el historial. Este resumen se revisó el **30-12-2026**: lo que vale es el texto de sus páginas, que puede cambiar.

- Las imágenes las suben sus usuarios, y los derechos son de sus dueños. fanart.tv no los concede.
- El uso comercial tiene condiciones aparte.
- Las imágenes recién subidas tardan unos 2 días en aparecer con una clave personal.
- Mantén al día el correo de tu cuenta. Pueden anular la clave sin avisar.

Las claves no se vuelven a mostrar ni se escriben en el registro. Van en las copias de seguridad de Home Assistant, pero no en las de esta aplicación.

## Importar un álbum

1. En **Añadir**, elige los archivos o un ZIP. En un ordenador puedes soltarlos ahí, o elegir una carpeta entera. Admite FLAC, M4A y MP3, y vídeos.
2. La aplicación lo busca en MusicBrainz. Si la coincidencia es clara, lo importa.
3. Si hay dudas, queda en espera, en la lista de **Añadir**. Es habitual, porque muchos discos tienen varias ediciones iguales. Puedes elegir una edición, pegar su enlace, importarlo con sus propias etiquetas o descartarlo.

Al importar se buscan la carátula y las letras que falten. Si no aparecen, se importa igual. Se puede desactivar en **Configuración**.

Si el álbum puede estar ya en la biblioteca, verás los dos comparados. Puedes completarlo, conservar los dos, descartar el nuevo o **sustituir** el que ya está. No hay nada marcado de antemano, y el botón no se activa hasta que eliges. Al sustituir, la carpeta antigua va entera a la papelera, y **Deshacer la importación** la devuelve a su sitio mientras nadie vacíe la papelera.

Si aparece **Un servicio de información no responde**, suele ser que MusicBrainz está saturado. Se vuelve a intentar solo durante unos diez minutos. Mientras tanto puedes decidir tú, por ejemplo importarlo con sus etiquetas. Si después sigue sin contestar, pulsa **Repetir la búsqueda** más tarde.

### Importar vídeos

- **Con las canciones de un álbum:** van a su carpeta, con el nombre que tenían. El álbum se busca solo por las canciones.
- **Solo vídeos:** quedan siempre en espera, porque los servicios de información no los conocen. Comprueba el artista y el álbum en **Corregir los datos**, y pulsa **Importar los vídeos**.
- **Extraer también el audio de los vídeos** es una casilla de **Añadir**. Está desmarcada: márcala antes de elegir los archivos. Si de alguno no se puede, el vídeo se importa igual y se dice cuál.

Caben 2 GB por subida. Un administrador de Home Assistant puede ampliarlo hasta 20 GB en la pestaña **Configuración** de la aplicación, en Home Assistant. Mientras se importa hace falta en Home Assistant el doble de lo que ocupen los archivos, o el triple si van en un ZIP.

### Corregir antes de importar

En un álbum en espera, **Corregir los datos** permite cambiar los títulos, números, artistas, letras y carátula de lo que has subido. Al guardar se vuelve a buscar, y el álbum sigue en espera hasta que decidas.

### Subir un álbum por partes

Sube las canciones que falten cuando las tengas. La aplicación reconoce el álbum y ofrece:

- **Completarlo**, si ya está en la biblioteca. Añade las canciones a su carpeta, sin cambiar las que hay, con su mismo título, artista, año y edición.
- **Unir las dos partes**, si la anterior sigue en espera. Después se vuelve a buscar el álbum entero.

Si alguna canción parece estar ya, te dice cuál y puedes añadir solo las que faltan. Las repetidas se descartan. **Deshacer** quita solo lo que añadió esa subida.

No se puede completar un álbum repartido en varias carpetas, como `CD1` y `CD2`.

### Otros archivos y deshacer

Se guardan también la carátula (`cover` o `folder`, en JPEG o PNG) y las letras `.lrc` que subas. El resto de archivos no se guarda, y se indica cuáles son.

**Deshacer** saca el álbum de la biblioteca y lo devuelve a la lista de espera. Si después lo descartas, va a la papelera. No borra otros archivos de su carpeta. Si alguno de los suyos ha cambiado desde la importación, no hace nada y te avisa.

## Editar

- **Un álbum:** ábrelo y elige **Datos y carátula** o **Letras**. Arriba está lo común a todas las canciones y abajo, lo de cada una. Debajo de cada dato que cambias se ve el de antes, salvo en las letras, y la barra de abajo dice cuántos hay sin guardar.
- **Una canción:** pulsa su título. Aquí está también la letra, que puedes escribir, pegar o cargar de un archivo `.lrc`.
- **Varias canciones:** márcalas en el álbum y pulsa **Editar**. En un móvil, pulsa antes **Elegir**.
- **Un artista:** ábrelo desde uno de sus álbumes y pulsa **Editar el artista**. Sirve para cambiar su nombre en todos sus álbumes, o su foto. El nombre está en dos campos: el del álbum y el de las canciones.

Mientras se guarda un álbum, en la biblioteca y en su página aparece **Guardando cambios**, con un enlace para ver cómo va. Hasta que termine nadie puede volver a editarlo. Lo que está en marcha sale también al principio de **Historial**.

Solo se cambia lo que tocas, y antes de guardar ves el antes y el después. Los archivos no se mueven ni cambian de nombre. Hasta 500 canciones de una vez; si pasan de 100, se pide otra confirmación.

- **Artistas:** si hay varios, sepáralos con punto y coma.
- **Género:** se elige en una lista, y pueden ser varios. El primero que marques es el principal. Si falta alguno, escríbelo en el buscador y pulsa **Crear**, o abre **Gestionar géneros**: no pierdes lo que estabas editando.
- **Carátula:** se guarda como `cover.jpg` y se cambia también dentro de las canciones que ya la tenían. Se convierte a JPEG, con un máximo de 1600 píxeles por lado.
- **Buscar carátula:** muestra las imágenes de esa edición en los servicios activados. El álbum tiene que estar identificado.
- **Buscar la letra:** la busca en los servicios activados, con preferencia por las sincronizadas. Al editar un álbum puedes buscar a la vez todas las que faltan y elegir cuáles guardas. LRCLIB admite unas 40 consultas por minuto entre todas las personas: si pide esperar, verás una cuenta atrás y seguirá solo. Si alguna falla, se conserva lo encontrado y puedes **Reintentar las que faltan**.
- **Letra:** se guarda en la etiqueta y en un archivo `.lrc`. Lo segundo se puede desactivar en **Configuración**.
- **Qué falta:** en **Biblioteca** puedes ver solo los álbumes sin carátula, sin año o con canciones sin letra.

Si al artista le cambias el nombre, se quitan sus identificadores de MusicBrainz, porque Music Assistant los usaría para volver al nombre anterior.

### Géneros

**Géneros**, en el menú, los muestra todos, con cuántos álbumes tiene cada uno. Son los de tus canciones, más los que alguien haya creado. Los que traiga un álbum al importarlo se añaden solos.

- **Crear** uno no cambia ningún archivo.
- **Renombrar, unir y eliminar** cambia las canciones que lo tienen. Antes verás cuántas son. Va álbum por álbum, y después se puede deshacer entero.
- Si dos se escriben casi igual, como «Rock» y «rock», te avisa. Márcalos y elige con qué nombre se quedan.
- Los archivos que no se pueden editar, como Ogg o MKV, conservan el género que tuvieran, y se indica cuántos son.

### Volver a identificar un álbum

Ábrelo y elige **Volver a identificar** en los tres puntos. Verás qué ediciones encajan y en qué se diferencian de lo que tienes. Marca solo los cambios que quieras. No se guarda nada hasta que lo aceptes.

### Deshacer un cambio

En **Historial**, abre el cambio y pulsa **Deshacer este cambio**. Los archivos vuelven a quedar exactamente como estaban. Se puede hacer durante 90 días, o los que elijas en **Configuración**. Si alguno ha cambiado después, no se toca ninguno: deshaz antes los cambios más recientes.

Para volver atrás se guardan en Home Assistant las etiquetas, carátulas y letras anteriores, no el audio. En **Historial** se ve cuánto ocupan. Si desinstalas la aplicación, se pierden.

## Historial

Dice quién ha hecho qué, cuándo y con qué resultado. Lo que está en marcha sale al principio. Lo ven todos, salvo los cambios de permisos y de configuración, que solo ven los administradores de Home Assistant.

Abre una línea para ver el detalle y, si se puede, deshacerla:

| Qué | Hasta cuándo se puede deshacer |
|---|---|
| Una edición, un cambio de género, una conversión o una reparación | 90 días, o los que elijas |
| Una importación | Mientras nadie cambie después sus archivos |
| Mover o renombrar una carpeta | 90 días, o los que elijas, si nadie ha ocupado el sitio anterior |
| Borrar un álbum o sustituirlo | Mientras siga en la papelera |
| Vaciar la papelera | No se puede |

## Si se piden muchos cambios en poco tiempo

Si alguien pide cambiar más de 1000 archivos en una hora, o quitar más de 500 de la biblioteca, sus cambios se detienen. Puede ser un trabajo grande, un error o una cuenta en otras manos. Un administrador de Home Assistant lo ve en **Configuración**, y elige entre dejar que siga o cancelar lo pendiente. Si deja que siga, hay que volver a pedir el último cambio, y esa vez se acepta aunque pase del límite. Lo ya hecho se puede deshacer.

También cuentan las restauraciones. A los administradores de Home Assistant no se les detiene.

## Archivos en otros formatos

La aplicación solo edita FLAC, M4A y MP3. Si hay música en otros formatos (WAV, AIFF, Ogg, Opus, WMA, APE, DSD…), **Biblioteca** te avisa. Pulsa **Revisar** para verlos por carpetas, escuchar los que admita tu navegador y elegir cuáles convertir.

| Original | Formato propuesto |
|---|---|
| Sin pérdida, como WAV o AIFF | FLAC. Suena exactamente igual, y se comprueba |
| Con pérdida, como Ogg o WMA | M4A de alta calidad. Se pierde muy poco, pero no es idéntico |
| DSD | FLAC a 88,2 kHz y 24 bits. No es idéntico |

- **El original no se toca.** Se crea un archivo nuevo al lado, con las etiquetas y la carátula que se puedan leer. Si no hay etiquetas, el título y el número salen del nombre del archivo.
- Se convierten de uno en uno y puedes salir de la página. Una canción muy larga puede hacer esperar a lo demás. **Cancelar lo que queda** detiene las que no han empezado. Lo encontrarás en **Historial**.
- El nuevo solo se guarda si se lee entero y dura lo mismo que el original.
- **Al terminar decides qué hacer con los originales:** mantenerlos o llevarlos a la papelera. Lo segundo solo puede hacerlo un administrador de la música. Mientras no decidas, se mantienen. Si mantienes los dos, Music Assistant puede mostrar cada canción dos veces.
- **Deshacer la conversión** quita los nuevos y recupera los originales, si siguen en la papelera.
- No se sobrescribe nada. Si ya hay un archivo con ese nombre, se pregunta antes.
- Los archivos protegidos contra copia (`.m4p`) y los que tienen varias pistas de audio no se convierten. Para los vídeos, consulta **Vídeos en Music Assistant**.
- Si el original tiene capítulos o un índice de canciones, el nuevo no los conserva. Por eso ese original se queda en su sitio.

Al subir un álbum, estos formatos se siguen rechazando.

## Archivos con problemas

Si alguna canción no se puede leer bien, **Biblioteca** te avisa. Pulsa **Ver qué les pasa** para ver la lista. También se señala en su álbum. El resto del álbum se puede editar con normalidad.

La biblioteca se revisa poco a poco después de cada lectura. En una grande, la primera vez puede tardar un buen rato, y la lista se va completando.

| Qué le pasa | Qué se puede hacer |
|---|---|
| Suena bien, pero está montado de una forma que no permite cambiar sus datos | Repararlo. Suele quedar exactamente igual |
| Por dentro es de otro tipo, como un MP3 que termina en `.m4a` | Repararlo. Si solo falla la extensión, solo cambia el nombre |
| Está cortado o dañado | Repararlo recupera lo que quede. Lo que falta no vuelve |
| Está vacío, solo tiene ceros o le falta la parte que dice cómo leerlo | No tiene arreglo. Sustitúyelo por otra copia |

- **Analizar y reparar** no cambia nada en la biblioteca. Prepara una copia arreglada, sin volver a comprimir el sonido, y te dice si suena igual y si falta algo. Puedes escuchar las dos y decidir.
- Si no queda igual, hay que marcar que la has revisado.
- Se conservan las etiquetas, la carátula y la letra que se puedan leer. Las que no, se rellenan con lo que la aplicación recuerda de la última lectura, y se dice cuáles son.
- **Sustituir por otra copia** admite FLAC, M4A y MP3. La copia recibe los datos que tenía la canción.
- **La original va a la papelera.** Para recuperarla, abre el cambio en **Historial** y pulsa **Deshacer este cambio**. Si después habías editado la nueva, te pide que lo confirmes: la nueva va entonces a la papelera, con sus cambios.
- Lo que prepares y no decidas en un día se borra solo.
- Todo esto solo lo puede hacer un administrador de la música.

## Carpetas y papelera

En **Carpetas** puedes crear, renombrar, mover y borrar carpetas de la biblioteca. Antes de mover ves el origen, el destino y cuántos archivos hay. Si el destino ya existe, no se mezcla ni se sobrescribe. Todo se puede deshacer desde **Historial**.

- **Renombrar una carpeta no cambia las etiquetas.** Para corregir el nombre de un artista o un álbum en Music Assistant, edita sus datos.
- **Borrar** una carpeta con contenido la lleva a la papelera, dentro de la propia biblioteca (`_papelera`). Music Assistant no la ve.
- **Para recuperar algo**, abre **Carpetas > Papelera** y pulsa **Recuperar**. Vuelve a su sitio. **Ver qué contiene** muestra sus archivos.
- **La papelera no se vacía sola.** Borrar para siempre es lo único que no se puede deshacer. Durante los primeros 7 días solo puede hacerlo un administrador de Home Assistant.
- Hasta 500 archivos de una vez. Si pasan de 100, se pide otra confirmación.

## Copias de seguridad

En **Copias**. Hay tres clases:

| | Qué guarda | Para qué |
|---|---|---|
| **Completa** | Toda la música, en otra carpeta de red | Recuperarlo todo |
| **Ligera** | Etiquetas, carátulas y letras, en un ZIP que descargas | Volver atrás tras una mala edición |
| **Descarga** | Un álbum, un artista o toda la biblioteca, en uno o varios ZIP | Tener la música en otro sitio |

> Una copia que está siempre conectada puede perderse a la vez que la biblioteca. Ten además otra en un disco que desconectes. Las copias de Home Assistant no incluyen la música.

### La copia completa

Necesita otra carpeta de red con uso **Multimedia**, escrita en **Configuración**. Puede hacerse sola cada ciertos días, de madrugada. La primera copia todo y las siguientes, solo lo que ha cambiado. De lo que cambia o desaparece se conserva la versión anterior, tantas copias atrás como elijas. Las de los últimos 7 días, y la última anterior, se conservan siempre, aunque sean más. Si no hay cambios, no se crea otra versión.

Se puede abrir sin la aplicación: en `musica` están los archivos, con sus carpetas de siempre. No cambies nada de su interior.

Si más de la mitad de la biblioteca ha cambiado o falta desde la última copia, la aplicación se detiene y pregunta. Así un desastre en la biblioteca no se lleva también la copia. También pasa después de restaurarlo todo: si la biblioteca está bien, pulsa **Hacerla de todas formas**. Solo puede un administrador de Home Assistant, y la copia anterior se guarda 30 días más.

La papelera no se copia.

### Restaurar

1. Elige una copia y pulsa **Restaurar**, o sube un ZIP descargado antes. Primero se comprueba: si está dañada, no se cambia nada.
2. Elige si lo quieres todo o solo una carpeta. Con la ligera, también si solo las carátulas o las letras.
3. Mira qué va a pasar. Solo se añade lo que falta. Si algo existe pero es distinto, no se toca, salvo que marques que quieres sustituirlo.
4. Confirma. Si se corta a la mitad, continúa sola al volver. Después puedes deshacerla.

La copia ligera reconoce las canciones por su sonido, aunque hayan cambiado de nombre o de carpeta. No puede recuperar canciones borradas, porque no contiene el audio.

## Music Assistant

Los cambios se ven cuando Music Assistant vuelve a leer la carpeta. Para que sea en unos segundos, crea una clave en Music Assistant, en **Ajustes > Perfil > Seguridad**, con un usuario administrador, y pégala en **Configuración**.

- Esa clave permite administrar Music Assistant. Se guarda en las opciones de la aplicación, que solo ven los administradores de Home Assistant.
- Caduca al año. Si deja de servir, verás un aviso en la aplicación, que por lo demás funciona igual.

Al hacer estos cambios, Music Assistant puede perder cosas:

| Al… | Favoritos | Listas de reproducción |
|---|---|---|
| Mover o renombrar una carpeta | Se conservan | Con la clave puesta, se ponen al día solas en unos minutos. Sin ella, deja de encontrar esas canciones: hay que volver a añadirlas |
| Llevar a la papelera | Se pierden, también si luego la recuperas | Deja de encontrarlas. Si la recuperas, vuelve a encontrarlas |
| Cambiar el nombre de un álbum o de un artista | Se pierde el favorito de ese álbum o artista, no el de sus canciones | No deberían cambiar |

Solo se ponen al día las listas de Music Assistant que ese usuario puede ver y cambiar. Las que vienen de otros servicios no se tocan. En las privadas de otras personas puede que haya que volver a añadir las canciones. Si alguna canción no se puede poner al día tras varios intentos, sale en **Historial**, y en la lista queda como estaba.

### Los géneros en Music Assistant

La aplicación guarda el género en cada canción. Si en Music Assistant un género solo muestra canciones, o le faltan álbumes, puede ser por esto:

- **No pasa el género a los álbumes y artistas.** Viene así de serie. En Music Assistant, abre los ajustes de tu carpeta de música y, en **Opciones de sincronización e importación**, activa **Propagar los géneros de las canciones a los álbumes y artistas**. Guarda y vuelve a sincronizar.
- **Tiene el género dos veces.** Trae los suyos, en inglés por dentro, y no siempre los reconoce en español: su «Clásica» y la de tus canciones pueden ser dos. En **Géneros**, dentro de Music Assistant, elige el de tus canciones, usa **Fusionar géneros** y pon como destino el que ya traía.
- **El álbum o el artista ya tiene otro género**, por ejemplo uno que ha encontrado en Internet. Entonces no recibe el de sus canciones.

Con la clave puesta, los dos primeros casos se avisan en **Géneros**. El aviso se quita solo uno o dos minutos después de arreglarlo. La aplicación no cambia los ajustes ni los géneros de Music Assistant.

## Compartir un álbum o una canción

Pulsa **Compartir** en la página del álbum, o elígelo en los tres puntos de una canción. Al abrir el enlace, la app de Music Assistant reproduce la música **en ese teléfono** y sustituye lo que estuviera sonando. No abre la ficha: la app aún no tiene un enlace para eso.

Pulsa **Copiar** y envíalo por la aplicación de mensajes que uses.

Hace falta la clave de Music Assistant puesta aquí y, en el teléfono, su app 1.0 o posterior con la sesión iniciada en el servidor de casa.

| Quién abre el enlace | Qué pasa |
|---|---|
| Con la app y la sesión en el servidor de casa | Suena en su teléfono |
| Con la app, sin sesión | La app le pide conectarse a un servidor, sin decirle a cuál |
| Con la app y la sesión en otro servidor | Busca ese número en el suyo. Al de casa no llega |
| Sin la app | Se abre la web pública de Music Assistant, con una página que no existe |

**A veces no hay enlace:**

- **Music Assistant todavía no lo tiene.** Prueba dentro de unos minutos.
- **Lo ha juntado con otra edición.** Trata como uno solo dos álbumes con el mismo título, artista y año, y mezcla las canciones de los que solo se diferencian en el año. Para separarlos del todo, cambia el título de uno, por ejemplo añadiendo «(Remastered)».
- **La biblioteca ha cambiado** desde que abriste la página. Vuelve a abrir el álbum.

Si a Music Assistant le faltan canciones de ese álbum, hay enlace, pero se avisa.

**Lo que conviene saber:**

- **El enlace no es una llave.** No caduca ni se anula, porque no abre nada. Quien decide quién entra es Music Assistant, con sus usuarios.
- **Para retirar el acceso a alguien**, desactiva su usuario en Music Assistant. Si pierde el teléfono, anula esa sesión.
- **Cada persona, con su propio usuario de Music Assistant**, sin permisos de administrador.
- **El acceso remoto de Music Assistant no es solo para la app.** También se entra desde un navegador, con el Remote ID y un usuario. El enlace no lleva ninguna de las dos cosas. No compartas el Remote ID ni su código QR fuera de casa.
- **Sin la app, la web pública de Music Assistant puede registrar la visita** y el número. Ese número no dice qué música es ni de qué casa.
- **Un enlace antiguo puede dejar de servir** si la música se quita y se vuelve a añadir en Music Assistant. Si este se empieza de cero, podría llevar a otra.
- **Si en un iPhone el enlace se abre en Safari**, no hay ningún ajuste para cambiarlo: lo decide el sistema.

## Espacio en Home Assistant

En **Espacio**, los administradores de la música ven cuánto queda libre en el disco de Home Assistant y qué ocupa la aplicación. La música y la papelera no cuentan: están en la carpeta de la biblioteca.

Lo que más puede ocupar son los álbumes en espera. No se borran solos, porque pueden ser la única copia: impórtalos o descártalos. Si alguno lleva más de una semana, se avisa.

Siempre se deja libre 1 GB. Con menos, no se importa ni se edita nada. El aviso sale cuando quedan menos de 3 GB.

## Si algo falla

| Aviso | Qué hacer |
|---|---|
| La biblioteca no está montada | Revisa la carpeta de red en Home Assistant. Lo pendiente continuará solo |
| La biblioteca está en solo lectura | Quita esa opción de la carpeta de red |
| Un archivo ha cambiado desde que abriste el editor | No se ha guardado nada. Vuelve a abrir el álbum y repite el cambio |
| No se puede editar una canción | Mira qué le pasa en **Archivos con problemas** |
| La carpeta ha cambiado, o ya hay algo en el destino | No se ha movido nada. Vuelve a abrir la carpeta y mira qué hay |
| Un servicio no responde | Repite la búsqueda más tarde, o impórtalo con sus etiquetas |
| La carpeta de las copias no está montada | Revisa esa carpeta de red. La biblioteca sigue funcionando |
| Music Assistant no acepta la clave | Crea otra en Music Assistant con un usuario administrador |
| Se han pedido muchos cambios en poco tiempo | Un administrador de Home Assistant tiene que revisarlo en **Configuración** |
| Hay un cambio a medias que no se puede terminar | No se guarda nada más hasta resolverlo. Mira el registro de la aplicación |
| No hay espacio suficiente en Home Assistant | Libera espacio en Home Assistant, no en el NAS |
| El proceso que guarda los cambios no responde | Mira el registro de la aplicación y reiníciala |

Si añades o quitas música por otra vía, pulsa **Volver a leer la biblioteca**, en el menú.

### Si sigue sin funcionar

Mira la pestaña **Registro** de la aplicación. Si pides ayuda en el repositorio, di la versión, que está en **Acerca de y licencia**, qué hiciste y qué esperabas. Antes de pegar el registro, quita los nombres y las rutas que no quieras hacer públicos.

## Límites conocidos

- Solo funciona en equipos x86-64, no en ARM como Raspberry Pi.
- Solo se editan FLAC, M4A y MP3, y los vídeos MP4, M4V y MOV.
- Hay una única biblioteca, compartida por todos.
- La interfaz solo está en español.
- No extrae CD ni descarga música.
- Los datos de los discos dependen de lo que haya en MusicBrainz.

## Actualizar y desinstalar

**Al actualizar** se conservan las opciones, los permisos y el historial. Lo que cambia está en **Registro de cambios**, en la página de la aplicación. Haz antes una copia de Home Assistant.

**Al desinstalar** se pierden los permisos, el historial y la posibilidad de deshacer, y también los álbumes que estén en espera: impórtalos antes. Tu música no se toca. En la biblioteca queda la carpeta `_papelera`, que puedes borrar a mano cuando ya no la necesites.

### Pasar de una instalación local al repositorio

Si copiaste la aplicación a mano y ahora la instalas desde el repositorio, para Home Assistant es **otra aplicación**. La biblioteca se comparte; lo demás empieza de cero.

| Se conserva, porque está en las carpetas de red | No pasa a la nueva |
|---|---|
| La música, con sus etiquetas, carátulas y letras | Los permisos de cada persona |
| Las copias completas, que siguen la misma serie | El historial y la posibilidad de deshacer |
| Lo que hay en la papelera, aunque sin su botón de recuperar | Los álbumes en espera y las copias ligeras |
| | Los servicios elegidos y la clave de fanart.tv |

La fecha de incorporación de los álbumes que importaste puede cambiar: la nueva se guía por la fecha de los archivos.

1. En la antigua, espera a que no haya nada en marcha. Importa o descarta lo que esté en espera, recupera de la papelera lo que quieras, deshaz lo que tengas pendiente y descarga las copias ligeras que te interesen.
2. Haz una copia completa de la música y otra de Home Assistant.
3. Copia las opciones: en la pestaña **Configuración** de la antigua, menú de los tres puntos, **Editar en YAML**. No compartas ese texto, porque lleva la clave de Music Assistant.
4. **Detén** la antigua y desactiva **Iniciar en el arranque** y **Vigilancia**. No la desinstales todavía. Nunca tengas las dos en marcha con la misma biblioteca.
5. Instala la nueva, pega las opciones del mismo modo e iníciala. Espera a que lea la biblioteca.
6. Comprueba que están tus álbumes, da los permisos y prueba a editar y deshacer.
7. Pasados unos días, desinstala la antigua.

**Para volver atrás** mientras no la hayas desinstalado, detén la nueva e inicia la antigua: conserva sus permisos, su historial y lo que tenía en espera. No podrá deshacer lo que la otra haya cambiado después.

Lo que quede en la papelera se puede recuperar a mano: cada carpeta de `_papelera` guarda dentro la ruta original. Muévela a su sitio desde el NAS, con la aplicación detenida.

## Palabras que se usan

- **Biblioteca:** la carpeta de red donde está tu música.
- **En espera:** un álbum que se ha subido y necesita que alguien decida.
- **Edición:** cada versión publicada de un disco. Cambian el año, el país o el número de canciones.
- **Etiquetas:** los datos que van dentro de cada archivo, como el título o el artista.
- **Letra sincronizada:** la que indica en qué momento se canta cada línea.
- **Supervisor:** la parte de Home Assistant que instala y actualiza las aplicaciones.

## Privacidad

El audio no sale de casa. A MusicBrainz solo van el artista, el título del álbum y los identificadores. A Cover Art Archive y a archive.org, donde están sus imágenes, el identificador de la edición. A LRCLIB, el título, el artista, el álbum y la duración de la canción. Si activas fanart.tv, le llega el identificador del álbum. Como en cualquier consulta, esos servicios ven la dirección de tu conexión y el nombre y la versión de la aplicación.

No hay telemetría ni cuentas propias. La aplicación guarda en Home Assistant el nombre de cada persona, su nivel y lo que ha hecho, para los permisos y el historial. Los archivos descartados se borran; el historial se conserva hasta que desinstalas.

## Derechos sobre la música

Usa la aplicación solo con música que tengas derecho a copiar. Las carátulas y las letras que encuentra son de sus autores: son para tu uso en casa, no para publicarlas. MusicBrainz es gratuito para uso no comercial. Si quieres usar la aplicación en un negocio, consulta antes las condiciones de cada servicio. Los archivos con protección contra copia no se convierten.

## Licencia

Software libre, con licencia **AGPL 3 o posterior**. Copyright 2026, los autores de Gestor de biblioteca musical. Puedes usarlo, cambiarlo y compartirlo con esa misma licencia. Si ofreces a otras personas una versión modificada, también a través de la red, tienes que darles su código. Se entrega sin ninguna garantía.

El texto completo, las licencias de los programas que utiliza y el código están en la propia aplicación, en **Acerca de y licencia**, al final del menú.

Es un proyecto independiente, sin relación con Home Assistant, Music Assistant ni los servicios de información que consulta.
