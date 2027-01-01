# Gestor de biblioteca musical para Home Assistant

Aplicación (add-on) de Home Assistant para que varias personas mantengan una biblioteca compartida. Hace tres cosas: **importar** álbumes nuevos, con metadatos, carátula y letras; **editar** lo que ya está en la biblioteca, como permite la aplicación Música del Mac; y **descargar y restaurar** copias de seguridad. Music Assistant (MA) lee después la biblioteca.

Lee `docs/ESPECIFICACION.md` antes de planificar o programar. Contiene los requisitos, la arquitectura, las fases y las preguntas abiertas.

## Reglas que no se rompen

1. **Importar nunca toca lo que ya estaba en la biblioteca.** Un archivo existente solo cambia si una persona lo edita, lo sustituye o lo restaura expresamente.
2. **Toda edición se puede deshacer.** Antes de escribir se guardan las etiquetas, carátulas y letras anteriores. El audio no se recodifica ni se altera. Solo se convierte cuando una persona lo pide, siempre en un archivo nuevo y sin modificar el original.
3. Ante un posible duplicado o una coincidencia dudosa, el álbum queda en espera. No se decide en silencio.
4. Si la biblioteca no está montada o no se puede escribir, no se importa ni se edita nada. Nunca se crea la carpeta de la biblioteca para salir del paso.
5. Un solo proceso escribe en la biblioteca, tanto al importar como al editar, y hace los cambios de uno en uno.
6. El audio nunca sale de casa. A Internet solo van las consultas de metadatos, carátulas y letras.
7. Solo software libre, sin cuentas ni claves de pago obligatorias.
8. Las pruebas usan bibliotecas de ejemplo generadas, nunca la biblioteca real.
9. La aplicación solo se usa a través de Home Assistant: no publica puertos, no maneja la contraseña del NAS y no sale de la carpeta de la biblioteca. Todo archivo subido se trata como no fiable. Detalles en el apartado de seguridad de la especificación.

## Decisiones tomadas

- Es una aplicación de Home Assistant, no un plugin de MA. Motivos en la especificación.
- El motor es [beets](https://beets.io/), con una web propia. No se reescribe la identificación de álbumes ni la escritura de etiquetas.
- El ripeo queda fuera: se hace en cada equipo con fre:ac.
- Hay una única biblioteca, compartida por todos.
- No hay cuentas propias: se usan las de Home Assistant. La aplicación solo guarda el nivel de permisos de cada persona, y solo un administrador de HA puede cambiarlo. Las personas nuevas empiezan solo con consulta.
- La ruta de la biblioteca es configurable. No se programa nada específico de una marca de NAS.

Si crees que una decisión es un error, explícalo y pregunta antes de cambiarla.

## Forma de trabajar

- Trabaja por fases, en el orden de la especificación. Al acabar cada una, enseña el resultado y espera confirmación.
- Presenta un plan antes de cada fase.
- Escribe primero las pruebas de las reglas 1 a 5 y 9.
- Comprueba en la documentación actual lo que dependa de versiones de Home Assistant, MA, beets o beets-flask.
- Fija las versiones de imágenes y dependencias.
- Distingue siempre entre lo probado y lo que falta por probar en el equipo real.
- No guardes en el repositorio contraseñas, direcciones IP ni nombres de personas.
- Interfaz y documentación en español. Código e identificadores en inglés.

## Pruebas

- Las automáticas usan respuestas grabadas de MusicBrainz, Cover Art Archive y LRCLIB, sin depender de la red.
- El audio de prueba se genera con ffmpeg: tonos cortos en FLAC, M4A y MP3.
- Respeta el límite de MusicBrainz de una petición por segundo e identifica la aplicación en el User-Agent, sin datos personales.
