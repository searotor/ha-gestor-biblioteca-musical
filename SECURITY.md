# Seguridad

## Avisar de un fallo

**No abras una incidencia pública.** En la pestaña **Security** de este repositorio, pulsa **Report a vulnerability**. Solo lo ven quienes lo mantienen.

Cuenta qué versión usas, qué hay que hacer para reproducirlo y qué permitiría. No envíes claves, música ni datos de tu casa.

Lo mantienen personas en su tiempo libre, así que no hay un plazo garantizado de respuesta.

## Versiones con soporte

Solo la última. La aplicación es experimental.

## Qué se protege

- Solo se entra a través de Home Assistant, que dice quién es cada persona. Hace falta el Supervisor **2026.10.4 o posterior**: los anteriores dejaban pasar los grupos que decía el navegador. Con uno antiguo o desconocido, nadie puede administrar la aplicación.
- Los permisos se comprueban en el servidor en cada petición.
- Ninguna ruta sale de la carpeta de la biblioteca, ni siquiera con enlaces.
- Lo que se sube se analiza con límites. ffmpeg funciona aparte, sin red y sin acceso a la biblioteca.
- Las claves no se muestran ni se escriben en el registro.

## Riesgos conocidos y aceptados

- **Un administrador de Home Assistant puede hacerlo todo**, y cualquier otra aplicación con permiso de escritura en `media` puede cambiar la biblioteca.
- **Las copias de Home Assistant incluyen las claves** de Music Assistant y de fanart.tv. Protégelas.
- **Los lectores de etiquetas funcionan con los permisos de la aplicación**, no aislados como ffmpeg. Están escritos en Python y tienen límites.
- **ffmpeg viene de la sección `universe` de Ubuntu**, que no garantiza actualizaciones de seguridad gratuitas.
- **Una copia siempre conectada puede perderse a la vez que la biblioteca.** Ten otra desconectada.

La [guía de instalación](docs/INSTALACION.md#7-configuración-de-seguridad) explica qué configurar fuera de la aplicación.
