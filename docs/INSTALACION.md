# Instalación y seguridad

Para la versión 0.1.0.dev15, **experimental**. Empieza con una **copia de unos pocos álbumes**, no con la biblioteca real.

Hace falta Home Assistant OS en un equipo x86-64 (`amd64`), con el **Supervisor 2026.10.4 o posterior**, unos 2 GB libres e Internet durante la instalación. La versión del Supervisor se ve en **Configuración > Acerca de**. Con una anterior, la aplicación funciona, pero nadie puede administrarla: no es seguro.

## 1. Preparar las carpetas en el NAS

1. Crea una carpeta compartida para las pruebas, por ejemplo `musica-pruebas`, y copia dentro unos cuantos álbumes.
2. Crea otra para las copias completas, por ejemplo `copias-musica`. Es opcional. Tiene que estar vacía y fuera de la de música. Para uso real, mejor en otro equipo o disco.
3. Da a la cuenta que usa Home Assistant permiso de lectura y escritura **solo en esas dos**.

La aplicación exige que cada una sea una carpeta compartida, o una ruta que Home Assistant monte directamente. No sirve una subcarpeta de algo ya montado.

## 2. Conectarlas a Home Assistant

En **Configuración > Sistema > Almacenamiento > Añadir almacenamiento**, una vez por carpeta:

- **Nombre:** por ejemplo, `musica_pruebas`. Será `/media/musica_pruebas`.
- **Uso:** Multimedia.
- **Protocolo:** Samba/Windows (CIFS), con la cuenta del paso anterior.
- Sin marcar **solo lectura**.

## 3. Añadir el repositorio

En **Configuración > Aplicaciones > Instalar aplicación**, abre el menú de los tres puntos, elige **Repositorios** y añade la dirección de este repositorio: `https://github.com/searotor/ha-gestor-biblioteca-musical`.

**Sin el repositorio**, por ejemplo para probar cambios tuyos:

1. Copia la carpeta `app`, con el nombre `music_library_manager`, en la de aplicaciones locales de Home Assistant. Con la aplicación oficial **Samba share**, es la carpeta compartida `local_apps`, o `addons` en versiones anteriores. Con la de SSH, `/local_apps` o `/addons`.
2. Comprueba que queda `local_apps/music_library_manager/config.yaml`, sin otra carpeta en medio.
3. Quita **Samba share** al terminar si no la usas, porque puede compartir también `/media` (apartado 7).

Elige una de las dos formas. Para Home Assistant son dos aplicaciones distintas, y no debe haber dos escribiendo en la misma biblioteca. Para pasar de una a otra, sigue los pasos del [manual](../app/DOCS.md#pasar-de-una-instalación-local-al-repositorio).

## 4. Instalar

1. Busca **Gestor de biblioteca musical**. Lleva la etiqueta «Experimental». Si no aparece, en el menú de los tres puntos pulsa **Buscar actualizaciones** y recarga la página.
2. Instálala. Home Assistant la construye en tu equipo, y tarda varios minutos.
3. En la pestaña **Configuración** de la aplicación, escribe la carpeta de la biblioteca, `/media/musica_pruebas`, y la de las copias, `/media/copias_musica`.
4. Si usas Music Assistant, pega su clave (ver la [guía de uso](../app/DOCS.md)). Es opcional.
5. Inicia la aplicación y activa **Mostrar en el panel lateral**.

Si no arranca, mira la pestaña **Registro**.

Cuando haya una versión nueva, Home Assistant la ofrecerá como cualquier otra actualización. Si la copiaste a mano, sustituye la carpeta y busca actualizaciones. Lo que cambia en cada versión está en **Registro de cambios**, en la página de la aplicación. Se conservan las opciones, los permisos y el historial. Si desinstalas, se pierden.

## 5. Primera prueba

Con la carpeta de pruebas:

1. **Biblioteca:** aparecen los álbumes que copiaste.
2. **Configuración:** entra con otra cuenta sin ser administradora. Solo puede consultar. Súbele el nivel desde la tuya, en **Configuración > Permisos**.
3. **Añadir:** importa un álbum nuevo. Comprueba que lo identifica, y que trae carátula y letras.
4. **Editar:** cambia el título y la carátula de un álbum. Mira el resultado en Music Assistant y escúchalo.
5. **Historial:** deshaz el cambio y después la importación.
6. **Copias:** haz una completa y una ligera.
7. **Carpetas:** borra un álbum. Va a la papelera. Recupéralo desde **Carpetas > Papelera**. Bórralo otra vez, restáuralo desde la copia completa y escúchalo.
8. **Otros formatos:** si la carpeta tiene algún WAV u Ogg, conviértelo, escúchalo y deshaz la conversión.
9. Repite una importación desde el móvil.

## 6. Pasar a la biblioteca real

Solo cuando lo anterior haya ido bien:

1. Ten una **copia completa de la biblioteca en un disco desconectado**, hecha por otro medio, y comprueba que se abre.
2. Revisa el apartado 7.
3. Añade la biblioteca real como almacenamiento de red y cambia la ruta en **Configuración**. Quita antes de la papelera y de **Añadir** lo que quede de las pruebas. El historial de las pruebas sigue ahí, pero ya no se podrá deshacer. Para las copias completas, usa otra carpeta vacía.
4. Empieza por importar, editar y deshacer un solo álbum.

En Music Assistant, deja desactivadas las opciones que escriben ReplayGain o identificadores en los archivos. Así solo hay un programa escribiendo.

## 7. Configuración de seguridad

La aplicación no puede garantizar nada de esto. El objetivo es que robar una contraseña o infectar un equipo de la casa no baste para perder la biblioteca.

### En el NAS

- [ ] **Una cuenta para Home Assistant**, limitada a la carpeta de música y a la de copias.
- [ ] **Otra de solo lectura para Music Assistant.** Solo protege si Music Assistant se conecta al NAS con ella. Si lee `/media`, tiene los mismos permisos de escritura que Home Assistant.
- [ ] **La de administración**, que no se usa a diario en ningún equipo.
- [ ] **SMB 3 con cifrado obligatorio** en la carpeta de música, sin invitados y con SMB 1 desactivado. Comprueba después que Home Assistant sigue conectando.
- [ ] **Cortafuegos del NAS:** SMB en esa carpeta solo desde Home Assistant. Las reglas del router no filtran entre equipos de la misma red o VLAN.
- [ ] **Instantáneas** que las cuentas anteriores no puedan borrar.
- [ ] **Otra copia** en un disco o equipo distinto, desconectada o con otras credenciales. Un RAID no es una copia de seguridad.

### En Home Assistant y en la red

- [ ] **NAS y Home Assistant sin abrir a Internet.** Desde fuera, solo por VPN.
- [ ] **No compartir `/media`** con la aplicación Samba de Home Assistant, o quitarla si no se usa.
- [ ] **Pocos administradores**, con verificación en dos pasos.
- [ ] **Tabletas de pared** con una cuenta sin administración y nivel **Consulta**.
- [ ] **Al retirar a un administrador**, reinicia el Supervisor para que tenga efecto al momento.
- [ ] **Las copias de Home Assistant** guardan la aplicación, sus permisos y su historial, pero no la música.
- [ ] **Probar la recuperación** antes de usar la biblioteca real, y repetirlo de vez en cuando.

### Riesgos que quedan

- **La copia completa está siempre conectada.** Si alguien controla Home Assistant, puede perderse a la vez que la biblioteca.
- **Quien controle Home Assistant puede escribir en la biblioteca.** También cualquier aplicación con permiso de escritura en `media`, incluida Music Assistant.
- **La papelera y el historial no protegen** frente a quien entre directamente en el NAS. Para eso están las instantáneas y la otra copia.

## 8. Licencia

**Gestor de biblioteca musical** es software libre: puedes redistribuirlo y modificarlo según los términos de la Licencia Pública General Affero de GNU (AGPL), versión 3 o, si lo prefieres, cualquier versión posterior. Copyright 2026, los autores de Gestor de biblioteca musical.

Se distribuye con la esperanza de que sea útil, pero **sin ninguna garantía**, ni siquiera la de que sirva para un fin concreto.

El texto completo está en el archivo `LICENSE`, y las licencias de los programas que utiliza, en `LICENCIAS.md`. Los dos se pueden leer en la aplicación, en **Acerca de y licencia**.
